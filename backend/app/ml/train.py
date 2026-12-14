from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import pickle
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd
from sqlalchemy import delete, select

from app.config import settings
from app.db import SessionLocal
from app.ml import registry
from app.ml.dataset import Panel, SequenceDataset, SplitBounds, TabularSet, build_panel
from app.ml.device import configure_threads, pick_device
from app.ml.evaluation import conformal_calibration, evaluation_report
from app.models import ModelRun, PredictionCache, TrainingJob
from app.utils import utcnow

log = logging.getLogger(__name__)

ARCH_ORDER = ("ridge", "lightgbm", "histgb", "extratrees", "patchtst", "moderntcn")
MIN_ENSEMBLE_VAL_ROWS = 80
MAX_ENSEMBLE_MEMBERS = 4
MIN_ENSEMBLE_WEIGHT = 0.02
# A weighted blend must beat the equal-weight blend by this much IC on the scoring sample
# (OOF + validation rows) before it replaces it; small validation slices are too noisy otherwise.
MIN_ENSEMBLE_IC_GAIN = 0.01
# Non-equal winners are pulled this far toward equal weights.
ENSEMBLE_SHRINK_TO_EQUAL = 0.5

Progress = Callable[[float, str], None]

SECTOR_FALLBACK = {
    "AAPL": "Technology",
    "AMD": "Technology",
    "AMZN": "Consumer Cyclical",
    "AVGO": "Technology",
    "COST": "Consumer Defensive",
    "GOOG": "Communication Services",
    "GOOGL": "Communication Services",
    "JPM": "Financial Services",
    "META": "Communication Services",
    "MSFT": "Technology",
    "NFLX": "Communication Services",
    "NVDA": "Technology",
    "TSLA": "Consumer Cyclical",
    "SPY": "ETF",
}


def _metrics(pred: np.ndarray, actual: np.ndarray) -> dict[str, float]:
    if len(pred) == 0:
        return {"ic": 0.0, "hit": 0.0, "mae": 0.0, "rmse": 0.0, "n": 0}
    mask = np.isfinite(pred) & np.isfinite(actual)
    pred, actual = pred[mask], actual[mask]
    if len(pred) < 5:
        return {"ic": 0.0, "hit": 0.0, "mae": 0.0, "rmse": 0.0, "n": int(len(pred))}
    ic = float(pd.Series(pred).rank().corr(pd.Series(actual).rank()))
    hit = float(np.mean(np.sign(pred) == np.sign(actual)))
    mae = float(np.mean(np.abs(pred - actual)))
    rmse = float(np.sqrt(np.mean((pred - actual) ** 2)))
    return {
        "ic": 0.0 if np.isnan(ic) else round(ic, 4),
        "hit": round(hit, 4),
        "mae": round(mae, 6),
        "rmse": round(rmse, 6),
        "n": int(len(pred)),
    }


def _fingerprint(panel: Panel, arch: str, horizon: int) -> str:
    payload = f"{arch}|{horizon}|{panel.window}|{len(panel.symbols)}|{panel.feature_cols}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


# Artifact root of the training run in progress (a versions/<id> dir); None -> flat model_dir.
_RUN_ROOT: Path | None = None


def _artifact_root() -> Path:
    return _RUN_ROOT if _RUN_ROOT is not None else settings.model_dir


def _model_dir(arch: str, horizon: int) -> Path:
    path = _artifact_root() / arch / f"h{horizon}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save_meta(arch: str, horizon: int, panel: Panel, metrics: dict, extra: dict) -> Path:
    path = _model_dir(arch, horizon)
    meta = {
        **panel.save_stats(),
        "arch": arch,
        "horizon": horizon,
        "metrics": metrics,
        "saved_at": utcnow().isoformat(),
        **extra,
    }
    (path / "meta.json").write_text(json.dumps(meta, indent=2))
    return path


def _train_torch(
    arch: str,
    panel: Panel,
    device: str,
    epochs: int,
    batch_size: int,
    lr: float,
    progress: Progress | None = None,
    progress_span: tuple[float, float] = (0, 1),
    target: str = "absolute",
) -> tuple[dict[str, float], dict[str, float], np.ndarray, np.ndarray, Path]:
    import torch
    from torch import nn
    from torch.utils.data import DataLoader

    from app.ml.models_moderntcn import ModernTCN
    from app.ml.models_patchtst import PatchTST

    train_ds = SequenceDataset(panel, "train", target=target)
    val_ds = SequenceDataset(panel, "val", target=target)
    test_ds = SequenceDataset(panel, "test", target=target)
    if len(train_ds) < 200 or len(val_ds) < 20:
        raise ValueError(f"Not enough windows for {arch}: train={len(train_ds)} val={len(val_ds)}")

    n_features = len(panel.feature_cols)
    if arch == "patchtst":
        model = PatchTST(n_features=n_features, window=panel.window)
    else:
        model = ModernTCN(n_features=n_features, window=panel.window)
    model.to(device)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))
    loss_fn = nn.HuberLoss(delta=1.0, reduction="none")
    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, drop_last=True)
    val_loader = DataLoader(val_ds, batch_size=batch_size * 2, shuffle=False)
    test_loader = DataLoader(test_ds, batch_size=batch_size * 2, shuffle=False)

    best_loss = float("inf")
    best_state: dict | None = None
    bad_epochs = 0

    def evaluate(loader) -> tuple[float, np.ndarray, np.ndarray]:
        model.eval()
        losses = []
        preds = []
        actuals = []
        with torch.no_grad():
            for xb, yb, _wb in loader:
                xb = xb.to(device)
                yb = yb.to(device)
                out = model(xb)
                losses.append(float(loss_fn(out, yb).mean().item()))
                preds.append(out.detach().cpu().numpy())
                actuals.append(yb.detach().cpu().numpy())
        if not preds:
            return float("inf"), np.array([]), np.array([])
        return float(np.mean(losses)), np.concatenate(preds) / 100.0, np.concatenate(actuals) / 100.0

    for epoch in range(epochs):
        model.train()
        for xb, yb, wb in train_loader:
            xb = xb.to(device)
            yb = yb.to(device)
            wb = wb.to(device)
            optimizer.zero_grad(set_to_none=True)
            raw = loss_fn(model(xb), yb)
            loss = (raw * wb).sum() / wb.sum().clamp_min(1e-6)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        scheduler.step()
        val_loss, val_pred, val_actual = evaluate(val_loader)
        if val_loss < best_loss - 1e-5:
            best_loss = val_loss
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            bad_epochs = 0
        else:
            bad_epochs += 1
        if progress:
            frac = (epoch + 1) / epochs
            value = progress_span[0] + frac * (progress_span[1] - progress_span[0])
            progress(value, f"{arch} epoch {epoch + 1}/{epochs} · val {val_loss:.4f}")
        if bad_epochs >= 5:
            break

    if best_state is not None:
        model.load_state_dict(best_state)
    _, val_pred, val_actual = evaluate(val_loader)
    _, test_pred, test_actual = evaluate(test_loader) if len(test_ds) else (0, np.array([]), np.array([]))
    val_metrics = _metrics(val_pred, val_actual)
    test_metrics = _metrics(test_pred, test_actual)
    path = _model_dir(arch, panel.horizon)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "arch": arch,
            "window": panel.window,
            "n_features": n_features,
            "feature_cols": panel.feature_cols,
        },
        path / "model.pt",
    )
    _save_meta(
        arch,
        panel.horizon,
        panel,
        {"val": val_metrics, "test": test_metrics},
        {"device": device, "epochs": epochs, "target": target},
    )
    return val_metrics, test_metrics, val_pred, test_pred, path


def _fit_predict(
    model,
    train: TabularSet,
    val: TabularSet,
    test: TabularSet,
    **fit_params: Any,
) -> tuple:
    model.fit(train.x, train.y, **fit_params)
    return model, model.predict(val.x), model.predict(test.x)


def _oof_fit_predict(arch: str, train_set: TabularSet, val_set: TabularSet) -> np.ndarray | None:
    """Lightweight OOF model training without disk I/O."""
    try:
        if arch == "ridge":
            from sklearn.linear_model import Ridge
            from sklearn.pipeline import make_pipeline
            from sklearn.preprocessing import StandardScaler

            model = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
            model.fit(train_set.x, train_set.y, ridge__sample_weight=train_set.sample_weights)
            return model.predict(val_set.x)
        elif arch == "lightgbm":
            import lightgbm as lgb

            model = lgb.LGBMRegressor(
                n_estimators=200,
                learning_rate=0.05,
                num_leaves=31,
                n_jobs=1,
                verbose=-1,
                random_state=42,
            )
            model.fit(train_set.x, train_set.y, sample_weight=train_set.sample_weights)
            return model.predict(val_set.x)
        elif arch == "histgb":
            from sklearn.ensemble import HistGradientBoostingRegressor

            model = HistGradientBoostingRegressor(
                max_iter=200,
                learning_rate=0.05,
                max_leaf_nodes=31,
                random_state=42,
            )
            model.fit(train_set.x, train_set.y, sample_weight=train_set.sample_weights)
            return model.predict(val_set.x)
        elif arch == "extratrees":
            from sklearn.ensemble import ExtraTreesRegressor

            model = ExtraTreesRegressor(
                n_estimators=100,
                min_samples_leaf=50,
                n_jobs=1,
                random_state=42,
            )
            model.fit(train_set.x, train_set.y, sample_weight=train_set.sample_weights)
            return model.predict(val_set.x)
    except Exception as exc:
        log.warning("OOF fit_predict failed for %s: %s", arch, exc)
    return None


def _oof_preds(
    panel: Panel,
    arch_runner: Any,
    target: str,
    k: int = 3,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Out-of-fold predictions from chronological expanding-window splits of the training span.

    Targets look ``horizon`` days ahead, so ``horizon`` rows are purged between each OOF
    train block and its validation block (on top of the dataset's own end-of-train trim).
    Returns (oof_pred, oof_actual, fold_id) concatenated across folds; empty arrays on failure.
    """
    import dataclasses

    arch = getattr(arch_runner, "__name__", "").replace("_train_", "")
    purge = max(0, int(panel.horizon))
    all_pred: list[np.ndarray] = []
    all_actual: list[np.ndarray] = []
    all_folds: list[np.ndarray] = []

    for oof_i in range(1, k):  # fold 0 has no prior data to train on
        new_splits = []
        for bounds in panel.splits:
            train_len = bounds.train_end
            fold_start = int(train_len * oof_i / k)
            fold_end = int(train_len * (oof_i + 1) / k)
            if fold_start < 1 or fold_end <= fold_start:
                # Symbol with too little history (e.g. a recent listing): it sits this fold out
                # rather than voiding the fold for the whole panel.
                new_splits.append(SplitBounds(train_end=0, val_start=0, val_end=0, test_start=0, total=bounds.total))
                continue
            new_splits.append(
                SplitBounds(
                    train_end=fold_start,
                    val_start=min(fold_start + purge, fold_end),
                    val_end=fold_end,
                    test_start=fold_end,
                    total=bounds.total,
                )
            )
        try:
            oof_panel = dataclasses.replace(panel, splits=new_splits)
            train_set = TabularSet(oof_panel, "train", target=target)
            val_set = TabularSet(oof_panel, "val", target=target)
            if len(train_set) < 100 or len(val_set) < 20:
                log.warning("OOF fold %d/%d for %s too small (train=%d, val=%d)", oof_i, k, arch, len(train_set), len(val_set))
                continue
            pred = _oof_fit_predict(arch, train_set, val_set)
            if pred is not None and len(pred) == len(val_set.y):
                all_pred.append(np.asarray(pred, dtype=np.float64))
                all_actual.append(val_set.y.copy())
                all_folds.append(np.full(len(pred), oof_i, dtype=np.int32))
        except Exception as exc:
            log.warning("OOF fold %d/%d failed for %s: %s", oof_i, k, arch, exc)

    if not all_pred:
        log.warning("OOF predictions unavailable for %s (no usable folds)", arch)
        return np.array([]), np.array([]), np.array([], dtype=np.int32)
    return np.concatenate(all_pred), np.concatenate(all_actual), np.concatenate(all_folds)


def _tune_ridge(panel: Panel, target: str, n_trials: int = 15) -> dict:
    """Tune Ridge alpha using Optuna. Returns best params dict."""
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)

    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)

    def objective(trial: optuna.Trial) -> float:
        alpha = trial.suggest_float("alpha", 0.01, 300.0, log=True)
        m = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
        m.fit(train.x, train.y, ridge__sample_weight=train.sample_weights)
        pred = m.predict(val.x)
        ic = float(_metrics(pred, val.y)["ic"])
        return ic if np.isfinite(ic) else -1.0

    study = optuna.create_study(direction="maximize")
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    return study.best_params


def _tune_lightgbm(panel: Panel, target: str, n_trials: int = 25) -> dict:
    """Tune LightGBM hyperparameters using Optuna. Returns best params dict."""
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    import lightgbm as lgb

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)

    def objective(trial: optuna.Trial) -> float:
        params = {
            "num_leaves": trial.suggest_int("num_leaves", 20, 80),
            "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.1, log=True),
            "min_child_samples": trial.suggest_int("min_child_samples", 20, 100),
            "reg_lambda": trial.suggest_float("reg_lambda", 0.1, 10.0, log=True),
        }
        m = lgb.LGBMRegressor(
            n_estimators=300,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            n_jobs=1,
            verbose=-1,
            random_state=42,
            **params,
        )
        m.fit(train.x, train.y, sample_weight=train.sample_weights)
        pred = m.predict(val.x)
        ic = float(_metrics(pred, val.y)["ic"])
        return ic if np.isfinite(ic) else -1.0

    study = optuna.create_study(direction="maximize")
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    return study.best_params


def _tune_histgb(panel: Panel, target: str, n_trials: int = 20) -> dict:
    """Tune HistGradientBoosting hyperparameters using Optuna. Returns best params dict."""
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)

    from sklearn.ensemble import HistGradientBoostingRegressor

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)

    def objective(trial: optuna.Trial) -> float:
        params = {
            "max_leaf_nodes": trial.suggest_int("max_leaf_nodes", 20, 63),
            "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.15, log=True),
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 20, 80),
            "l2_regularization": trial.suggest_float("l2_regularization", 0.1, 10.0, log=True),
        }
        m = HistGradientBoostingRegressor(
            max_iter=200,
            max_features=0.8,
            early_stopping=False,
            random_state=42,
            **params,
        )
        m.fit(train.x, train.y, sample_weight=train.sample_weights)
        pred = m.predict(val.x)
        ic = float(_metrics(pred, val.y)["ic"])
        return ic if np.isfinite(ic) else -1.0

    study = optuna.create_study(direction="maximize")
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    return study.best_params


def _train_ridge(
    panel: Panel,
    target: str = "absolute",
    tune_hyperparams: bool = False,
) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    from joblib import dump
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)
    test = TabularSet(panel, "test", target=target)
    if len(train) < 200:
        raise ValueError("Not enough rows for ridge")

    # Optuna tuning (best-effort; falls back to grid search on failure)
    tuned_alpha: float | None = None
    if tune_hyperparams:
        try:
            best = _tune_ridge(panel, target, n_trials=15)
            tuned_alpha = float(best.get("alpha", 1.0))
            log.info("Ridge Optuna best alpha=%.4f", tuned_alpha)
        except Exception as exc:
            log.debug("Ridge Optuna tuning failed, using grid search: %s", exc)

    if tuned_alpha is not None:
        best_alpha = tuned_alpha
    else:
        best_alpha = 1.0
        best_ic = -np.inf
        for alpha in (0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0):
            candidate = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
            candidate.fit(train.x, train.y, ridge__sample_weight=train.sample_weights)
            pred = candidate.predict(val.x)
            ic = float(_metrics(pred, val.y)["ic"])
            if ic > best_ic:
                best_ic = ic
                best_alpha = alpha

    model = make_pipeline(StandardScaler(), Ridge(alpha=best_alpha))
    model, val_pred, test_pred = _fit_predict(
        model, train, val, test, ridge__sample_weight=train.sample_weights
    )
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("ridge", panel.horizon)
    dump(model, path / "model.joblib")
    reg = model.named_steps.get("ridge")
    importance = {}
    if reg is not None and hasattr(reg, "coef_") and len(reg.coef_) == len(panel.feature_cols):
        importance = {col: float(abs(c)) for col, c in zip(panel.feature_cols, reg.coef_)}
    _save_meta(
        "ridge",
        panel.horizon,
        panel,
        {"val": val_metrics, "test": test_metrics},
        {"alpha": best_alpha, "target": target, "feature_importance": importance},
    )
    return val_metrics, test_metrics, path, val_pred, test_pred


def _train_lightgbm(
    panel: Panel,
    target: str = "absolute",
    tune_hyperparams: bool = False,
) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    import lightgbm as lgb

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)
    test = TabularSet(panel, "test", target=target)
    if len(train) < 200:
        raise ValueError("Not enough rows for lightgbm")

    # Default hyperparams - more regularised than the LightGBM defaults to improve OOS IC
    lgbm_params: dict[str, Any] = {
        "num_leaves": 50,
        "learning_rate": 0.015,
        "min_child_samples": 80,
        "reg_lambda": 3.0,
    }

    # Optuna tuning (best-effort)
    if tune_hyperparams:
        try:
            best = _tune_lightgbm(panel, target, n_trials=25)
            lgbm_params.update(best)
            log.info("LightGBM Optuna best params: %s", best)
        except Exception as exc:
            log.debug("LightGBM Optuna tuning failed, using defaults: %s", exc)

    model = lgb.LGBMRegressor(
        n_estimators=1000,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        n_jobs=1,
        verbose=-1,
        random_state=42,
        **lgbm_params,
    )
    model.fit(
        train.x,
        train.y,
        eval_set=[(val.x, val.y)],
        callbacks=[lgb.early_stopping(50, verbose=False)],
        sample_weight=train.sample_weights,
    )
    val_pred = model.predict(val.x)
    test_pred = model.predict(test.x)
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("lightgbm", panel.horizon)
    model.booster_.save_model(str(path / "model.txt"))
    gain = model.booster_.feature_importance(importance_type="gain")
    importance = {col: float(v) for col, v in zip(panel.feature_cols, gain)}
    _save_meta(
        "lightgbm",
        panel.horizon,
        panel,
        {"val": val_metrics, "test": test_metrics},
        {"best_iteration": int(model.best_iteration_ or 0), "target": target, "feature_importance": importance},
    )
    return val_metrics, test_metrics, path, val_pred, test_pred


def _train_histgb(
    panel: Panel,
    target: str = "absolute",
    tune_hyperparams: bool = False,
) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    from joblib import dump
    from sklearn.ensemble import HistGradientBoostingRegressor

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)
    test = TabularSet(panel, "test", target=target)
    if len(train) < 200:
        raise ValueError("Not enough rows for histgb")

    # Default hyperparams
    histgb_params: dict[str, Any] = {
        "max_leaf_nodes": 31,
        "learning_rate": 0.05,
        "min_samples_leaf": 60,
        "l2_regularization": 1.0,
    }

    # Optuna tuning (best-effort)
    if tune_hyperparams:
        try:
            best = _tune_histgb(panel, target, n_trials=20)
            histgb_params.update(best)
            log.info("HistGB Optuna best params: %s", best)
        except Exception as exc:
            log.debug("HistGB Optuna tuning failed, using defaults: %s", exc)

    model = HistGradientBoostingRegressor(
        max_iter=350,
        max_features=0.8,
        early_stopping=False,
        random_state=42,
        **histgb_params,
    )
    model, val_pred, test_pred = _fit_predict(
        model, train, val, test, sample_weight=train.sample_weights
    )
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("histgb", panel.horizon)
    dump(model, path / "model.joblib")
    importance = {}
    if hasattr(model, "feature_importances_") and len(model.feature_importances_) == len(panel.feature_cols):
        importance = {col: float(v) for col, v in zip(panel.feature_cols, model.feature_importances_)}
    _save_meta(
        "histgb", panel.horizon, panel, {"val": val_metrics, "test": test_metrics},
        {"target": target, "feature_importance": importance},
    )
    return val_metrics, test_metrics, path, val_pred, test_pred


def _tune_extratrees(panel: Panel, target: str, n_trials: int = 10) -> dict:
    """Tune ExtraTrees hyperparameters using Optuna. Returns best params dict."""
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)

    from sklearn.ensemble import ExtraTreesRegressor

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)

    def objective(trial: optuna.Trial) -> float:
        params = {
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 20, 100),
            "max_features": trial.suggest_categorical("max_features", ["sqrt", 0.5, 0.7]),
            "n_estimators": trial.suggest_int("n_estimators", 200, 500, step=100),
        }
        m = ExtraTreesRegressor(max_depth=None, n_jobs=1, random_state=42, **params)
        m.fit(train.x, train.y, sample_weight=train.sample_weights)
        pred = m.predict(val.x)
        ic = float(_metrics(pred, val.y)["ic"])
        return ic if np.isfinite(ic) else -1.0

    study = optuna.create_study(direction="maximize")
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    return study.best_params


def _train_extratrees(
    panel: Panel,
    target: str = "absolute",
    tune_hyperparams: bool = False,
) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    from joblib import dump
    from sklearn.ensemble import ExtraTreesRegressor

    train = TabularSet(panel, "train", target=target)
    val = TabularSet(panel, "val", target=target)
    test = TabularSet(panel, "test", target=target)
    if len(train) < 200:
        raise ValueError("Not enough rows for extratrees")

    et_params: dict[str, Any] = {
        "min_samples_leaf": 50,
        "max_features": 0.6,
        "n_estimators": 300,
    }

    if tune_hyperparams:
        try:
            best = _tune_extratrees(panel, target, n_trials=10)
            et_params.update(best)
            log.info("ExtraTrees Optuna best params: %s", best)
        except Exception as exc:
            log.debug("ExtraTrees Optuna tuning failed, using defaults: %s", exc)

    model = ExtraTreesRegressor(
        max_depth=None,
        n_jobs=1,
        random_state=42,
        **et_params,
    )
    model, val_pred, test_pred = _fit_predict(
        model, train, val, test, sample_weight=train.sample_weights
    )
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("extratrees", panel.horizon)
    dump(model, path / "model.joblib")
    importance = {}
    if hasattr(model, "feature_importances_") and len(model.feature_importances_) == len(panel.feature_cols):
        importance = {col: float(v) for col, v in zip(panel.feature_cols, model.feature_importances_)}
    _save_meta(
        "extratrees", panel.horizon, panel, {"val": val_metrics, "test": test_metrics},
        {"target": target, "feature_importance": importance},
    )
    return val_metrics, test_metrics, path, val_pred, test_pred


def _normalized(weights: dict[str, float]) -> dict[str, float]:
    clean = {name: max(0.0, float(value)) for name, value in weights.items() if float(value) > 0}
    total = sum(clean.values())
    if total <= 0:
        return {}
    return {name: round(value / total, 6) for name, value in clean.items()}


def _blend(preds: dict[str, np.ndarray], weights: dict[str, float]) -> np.ndarray:
    names = [name for name in weights if name in preds]
    if not names:
        return np.array([])
    total = sum(weights[name] for name in names)
    if total <= 0:
        return np.array([])
    result = np.zeros_like(next(iter(preds.values())), dtype=np.float64)
    for name in names:
        result += (weights[name] / total) * preds[name]
    return result


def _slice_metrics(
    dates: list,
    pred: np.ndarray,
    actual: np.ndarray,
    bins: int = 4,
) -> list[dict[str, Any]]:
    if len(pred) == 0 or len(dates) != len(pred):
        return []
    order = np.argsort([getattr(value, "toordinal", lambda: 0)() for value in dates])
    pred = np.asarray(pred, dtype=np.float64)[order]
    actual = np.asarray(actual, dtype=np.float64)[order]
    ordered_dates = [dates[index] for index in order]
    output = []
    for chunk in np.array_split(np.arange(len(pred)), bins):
        if len(chunk) < 20:
            continue
        metrics = _metrics(pred[chunk], actual[chunk])
        output.append(
            {
                "from": str(ordered_dates[int(chunk[0])]),
                "to": str(ordered_dates[int(chunk[-1])]),
                **metrics,
            }
        )
    return output


def _select_ensemble(
    val_preds: dict[str, np.ndarray],
    test_preds: dict[str, np.ndarray],
    y_val: np.ndarray,
    y_test: np.ndarray,
    *,
    oof_preds: dict[str, tuple[np.ndarray, np.ndarray]] | None = None,
) -> dict[str, Any]:
    names = [
        name
        for name in ARCH_ORDER
        if name in val_preds
        and name in test_preds
        and len(val_preds[name]) == len(y_val)
        and len(test_preds[name]) == len(y_test)
    ]
    eligible = [
        name for name in names if float(np.nanstd(np.asarray(val_preds[name]))) > 1e-9
    ]
    if eligible:
        names = eligible
    if not names:
        return {"selection": "baseline", "weights": {"baseline": 1.0}, "candidates": {}}

    clean_val = {
        name: np.nan_to_num(np.asarray(val_preds[name], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        for name in names
    }
    clean_test = {
        name: np.nan_to_num(np.asarray(test_preds[name], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        for name in names
    }
    yv = np.nan_to_num(np.asarray(y_val, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    yt = np.nan_to_num(np.asarray(y_test, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)

    candidates: dict[str, dict[str, Any]] = {}

    # Scoring sample: OOF rows (aligned across models: same TabularSet per fold) + validation.
    score_preds = dict(clean_val)
    ys = yv
    score_source = "val"
    if oof_preds:
        lengths = {len(oof_preds[n][0]) for n in names if n in oof_preds}
        if len(lengths) == 1 and all(n in oof_preds for n in names) and next(iter(lengths)) >= 20:
            ref_actual = np.nan_to_num(np.asarray(oof_preds[names[0]][1], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
            score_preds = {
                n: np.concatenate([
                    np.nan_to_num(np.asarray(oof_preds[n][0], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0),
                    clean_val[n],
                ])
                for n in names
            }
            ys = np.concatenate([ref_actual, yv])
            score_source = "oof+val"

    def ic_lcb(ic: float, sample_size: int) -> float:
        if sample_size <= 5:
            return -1.0
        clipped = float(np.clip(ic, -0.999, 0.999))
        adjusted = np.arctanh(clipped) - 1.96 / np.sqrt(sample_size - 3)
        return float(np.tanh(adjusted))

    def evaluate(weights: dict[str, float]) -> dict[str, Any] | None:
        normalized = _normalized(weights)
        if not normalized:
            return None
        val_blend = _blend(clean_val, normalized)
        test_blend = _blend(clean_test, normalized)
        if len(val_blend) != len(yv) or len(test_blend) != len(yt):
            return None
        val_metrics = _metrics(val_blend, yv)
        score_metrics = _metrics(_blend(score_preds, normalized), ys)
        return {
            "weights": normalized,
            "val": val_metrics,
            "test": _metrics(test_blend, yt),
            "val_ic_lcb": round(ic_lcb(float(val_metrics.get("ic") or 0.0), len(yv)), 4),
            "score": {
                "ic": score_metrics.get("ic"),
                "n": int(len(ys)),
                "ic_lcb": round(ic_lcb(float(score_metrics.get("ic") or 0.0), len(ys)), 4),
            },
        }

    def add(name: str, weights: dict[str, float]) -> None:
        entry = evaluate(weights)
        if entry is not None:
            candidates[name] = entry

    for name in names:
        add(f"single:{name}", {name: 1.0})

    add("equal", {name: 1.0 for name in names})

    # Prefer OOF IC scores for scoring when available; fall back to val for missing arches
    def _arch_ic_for_scoring(name: str) -> float:
        if oof_preds and name in oof_preds:
            oof_p, oof_a = oof_preds[name][:2]
            if len(oof_p) >= 5 and len(oof_p) == len(oof_a):
                oof_p_clean = np.nan_to_num(np.asarray(oof_p, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
                oof_a_clean = np.nan_to_num(np.asarray(oof_a, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
                return max(0.0, float(_metrics(oof_p_clean, oof_a_clean)["ic"]))
        return max(0.0, float(_metrics(clean_val[name], yv)["ic"]))

    def _arch_rmse_for_scoring(name: str) -> float:
        if oof_preds and name in oof_preds:
            oof_p, oof_a = oof_preds[name][:2]
            if len(oof_p) >= 5 and len(oof_p) == len(oof_a):
                oof_p_clean = np.nan_to_num(np.asarray(oof_p, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
                oof_a_clean = np.nan_to_num(np.asarray(oof_a, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
                return 1.0 / max(1e-6, float(_metrics(oof_p_clean, oof_a_clean)["rmse"]))
        return 1.0 / max(1e-6, float(_metrics(clean_val[name], yv)["rmse"]))

    ic_scores = {name: _arch_ic_for_scoring(name) for name in names}
    add("ic_weighted", ic_scores)

    rmse_scores = {name: _arch_rmse_for_scoring(name) for name in names}
    add("inverse_rmse", rmse_scores)

    try:
        from scipy.optimize import nnls

        matrix = np.column_stack([clean_val[name] for name in names])
        coefficients, _ = nnls(matrix, yv)
        add("nnls", {name: float(coef) for name, coef in zip(names, coefficients)})
    except Exception as exc:  # pragma: no cover
        log.debug("NNLS ensemble failed: %s", exc)

    counts = {name: 0 for name in names}
    running = np.zeros_like(yv)
    for step in range(12):
        best_name = min(
            names,
            key=lambda name: float(_metrics((running + clean_val[name]) / (step + 1), yv)["rmse"]),
        )
        counts[best_name] += 1
        running = running + clean_val[best_name]
    add("greedy", {name: float(count) for name, count in counts.items()})

    # OOF stacking: per-fold NNLS -> shrink toward equal by fold instability -> drop/cap.
    stacking: dict[str, Any] | None = None
    if oof_preds:
        try:
            from app.ml.ensemble_weights import fold_nnls_weights, shrink_and_cap

            stack_names = [name for name in names if name in oof_preds and len(oof_preds[name]) >= 3]
            fold_weights = fold_nnls_weights(oof_preds, stack_names)
            if fold_weights:
                stacking = shrink_and_cap(fold_weights)
                stacking["fold_weights"] = [
                    {name: round(float(value), 6) for name, value in weights.items()} for weights in fold_weights
                ]
                stacking["models"] = stack_names
                add("oof_stacked", stacking["weights"])
        except Exception as exc:  # pragma: no cover
            log.debug("OOF stacking failed: %s", exc)

    # Selection: equal weights by default. A weighted blend (never a single model) replaces it
    # only when it beats equal by MIN_ENSEMBLE_IC_GAIN on the scoring sample with a positive
    # IC lower bound, and its weights are then shrunk toward equal.
    guard = None
    selection = "equal" if "equal" in candidates else next(iter(candidates))
    if len(ys) < MIN_ENSEMBLE_VAL_ROWS:
        guard = f"low_val_rows:{len(ys)}<{MIN_ENSEMBLE_VAL_ROWS}"
    elif "equal" in candidates:
        equal_ic = float(candidates["equal"]["score"].get("ic") or 0.0)
        challengers = [
            name for name in candidates
            if not name.startswith("single:") and name != "equal" and len(candidates[name]["weights"]) > 1
        ]
        best = max(challengers, key=lambda n: float(candidates[n]["score"].get("ic") or 0.0), default=None)
        if best is not None:
            best_score = candidates[best]["score"]
            gain = float(best_score.get("ic") or 0.0) - equal_ic
            if gain >= MIN_ENSEMBLE_IC_GAIN and float(best_score.get("ic_lcb") or 0.0) > 0.0:
                selection = best
            else:
                guard = f"equal_default:{best} gain {gain:+.4f}<{MIN_ENSEMBLE_IC_GAIN}"
    if selection != "equal" and selection != "oof_stacked" and "equal" in candidates:
        lam = ENSEMBLE_SHRINK_TO_EQUAL
        eq = candidates["equal"]["weights"]
        raw = candidates[selection]["weights"]
        shrunk = evaluate({n: (1 - lam) * raw.get(n, 0.0) + lam * eq.get(n, 0.0) for n in set(eq) | set(raw)})
        if shrunk is not None:
            candidates[selection] = {**shrunk, "raw_weights": raw}
    chosen = candidates[selection]
    pruned = {name: value for name, value in chosen["weights"].items() if value >= MIN_ENSEMBLE_WEIGHT}
    if pruned and len(pruned) < len(chosen["weights"]):
        chosen = {**chosen, **(evaluate(pruned) or {})}
    if len(chosen["weights"]) > MAX_ENSEMBLE_MEMBERS:
        top = sorted(chosen["weights"].items(), key=lambda item: item[1], reverse=True)[:MAX_ENSEMBLE_MEMBERS]
        chosen = {**chosen, **(evaluate(dict(top)) or {})}
        guard = (guard + "; " if guard else "") + f"max_members:{MAX_ENSEMBLE_MEMBERS}"
    candidates[selection] = chosen

    torch_archs = [name for name in names if name in ("patchtst", "moderntcn")]
    preferred_torch = None
    if torch_archs:
        preferred_torch = max(
            torch_archs, key=lambda name: float(_metrics(clean_val[name], yv)["ic"])
        )

    # Baselines on the same test rows: a random walk (zero forecast -> no ranking skill) and
    # the equal-weight blend of every candidate model. Used by the promotion gate.
    baselines = {
        "random_walk": {
            "ic": 0.0,
            "hit": 0.0,
            "mae": round(float(np.mean(np.abs(yt))), 6) if len(yt) else 0.0,
            "rmse": round(float(np.sqrt(np.mean(yt**2))), 6) if len(yt) else 0.0,
            "n": int(len(yt)),
        },
        "equal_weight": (candidates.get("equal") or {}).get("test") or {},
    }
    if stacking is not None:
        stacking["selected"] = selection == "oof_stacked"
        stacking["final_weights"] = chosen["weights"]

    return {
        "selection": selection,
        "weights": chosen["weights"],
        "val": chosen["val"],
        "test": chosen["test"],
        "candidates": candidates,
        "preferred_torch": preferred_torch,
        "guard": guard,
        "score_source": score_source,
        "stacking": stacking,
        "baselines": baselines,
    }


def _evaluate_chronos(panel: Panel, max_samples: int = 24) -> dict[str, float]:
    try:
        from app.ml.chronos_adapter import forecast_closes
    except Exception as exc:  # pragma: no cover
        log.info("Chronos unavailable: %s", exc)
        return {}
    pairs = []
    for index, bounds in enumerate(panel.splits):
        candidates = list(range(max(panel.window, bounds.val_start), bounds.val_end))
        if candidates:
            pairs.append((index, candidates[-1]))
    pairs = pairs[:max_samples]
    preds, actuals = [], []
    for symbol_index, t_end in pairs:
        closes = panel.closes[symbol_index][: t_end + 1]
        if len(closes) < 64:
            continue
        result = forecast_closes(closes[-512:], panel.horizon)
        if not result:
            continue
        preds.append(result["median_return"])
        actuals.append(float(panel.targets[symbol_index][t_end]))
    if len(preds) < 5:
        return {}
    return _metrics(np.array(preds), np.array(actuals))


async def _update_job(job_id: str, **fields: Any) -> None:
    async with SessionLocal() as session:
        job = await session.get(TrainingJob, job_id)
        if job is None:
            return
        for key, value in fields.items():
            setattr(job, key, value)
        job.progress = max(0.0, min(100.0, float(getattr(job, "progress", 0))))
        session.add(job)
        await session.commit()


async def _register_run(
    arch: str,
    horizon: int,
    metrics: dict,
    path: Path,
    fingerprint: str,
    device: str,
    universe: str,
) -> None:
    async with SessionLocal() as session:
        run = ModelRun(
            arch=arch,
            version=datetime.utcnow().strftime("%Y%m%d%H%M%S"),
            universe=universe,
            horizon=horizon,
            status="trained",
            device=device,
            metrics_json=metrics,
            artifact_path=str(path),
            fingerprint=fingerprint,
            started_at=utcnow(),
            finished_at=utcnow(),
        )
        session.add(run)
        await session.commit()


def _db_path() -> str:
    url = settings.database_url
    return url.split("///")[-1] if "///" in url else url


def _update_job_sync(job_id: str, progress: float, message: str) -> None:
    import sqlite3

    try:
        with sqlite3.connect(_db_path(), timeout=10) as conn:
            conn.execute(
                "UPDATE training_jobs SET progress = ?, message = ? WHERE id = ?",
                (max(0.0, min(99.0, float(progress))), message[:500], job_id),
            )
            conn.commit()
    except Exception as exc:  # pragma: no cover
        log.debug("Job progress update failed: %s", exc)


async def _sector_map(symbols: list[str]) -> dict[str, str]:
    from app.models import FundamentalSnapshot

    output = {symbol: SECTOR_FALLBACK[symbol] for symbol in symbols if symbol in SECTOR_FALLBACK}
    try:
        async with SessionLocal() as session:
            rows = await session.execute(
                select(FundamentalSnapshot.symbol, FundamentalSnapshot.payload_json).where(
                    FundamentalSnapshot.symbol.in_(symbols)
                )
            )
            for symbol, payload in rows.all():
                sector = str((payload or {}).get("sector") or "").strip()
                if sector:
                    output[symbol] = sector
    except Exception as exc:  # pragma: no cover
        log.debug("Sector map failed: %s", exc)
    return output


async def _sync_bars(session, symbols: list[str]) -> None:
    from app.services import bars

    for symbol in symbols:
        try:
            await bars.ensure_daily_bars(session, symbol, years=20, force=False)
        except Exception as exc:  # pragma: no cover
            log.debug("Bar sync failed for %s: %s", symbol, exc)


async def run_training(job_id: str, config: dict[str, Any]) -> dict[str, Any]:
    preset = config.get("preset", "fast")
    horizons = config.get("horizons") or [5]
    universe = config.get("universe", preset)
    if config.get("symbols"):
        symbols = [str(s).upper() for s in config["symbols"]]
    elif preset == "deep":
        symbols = settings.deep_universe_list
    elif preset == "standard":
        symbols = settings.standard_universe_list
    else:
        symbols = settings.fast_universe_list

    epochs = int(config.get("epochs") or {"fast": 3, "standard": 6, "deep": 12}.get(preset, 4))
    window = int(config.get("window") or {"fast": 64, "standard": 96, "deep": 128}.get(preset, 96))
    batch_size = int(config.get("batch_size") or 128)
    lr = float(config.get("lr") or 3e-4)
    include_chronos = bool(config.get("include_chronos", preset != "fast"))
    include_torch = bool(config.get("include_torch", True))
    tune_hyperparams = bool(config.get("tune_hyperparams", True))
    target = str(config.get("target") or "rank").lower()
    if target not in {"absolute", "rank", "excess"}:
        target = "rank"
    device = pick_device(config.get("device", "auto"))
    configure_threads(4)

    global _RUN_ROOT
    from app.ml import versioning

    version = versioning.new_version_id(config)
    run_root = versioning.versions_dir() / version
    run_root.mkdir(parents=True, exist_ok=True)
    _RUN_ROOT = run_root

    await _update_job(
        job_id,
        status="running",
        device=device,
        started_at=utcnow(),
        message=f"Preparing {len(symbols)} symbols on {device}",
        progress=1,
    )

    try:
        async with SessionLocal() as session:
            await _sync_bars(session, symbols)
        from app.ml.dataset import ensure_signal_history

        async with SessionLocal() as session:
            await ensure_signal_history(session, symbols)

        summary: dict[str, Any] = {
            "horizons": {},
            "device": device,
            "symbols": len(symbols),
            "target": target,
            "include_torch": include_torch,
            "version": version,
        }
        trained_ensembles: dict[int, dict[str, Any]] = {}
        manifest_features: dict[str, Any] = {}
        total_steps = max(1, len(horizons) * 7)
        step = 0

        for horizon in horizons:
            async with SessionLocal() as session:
                panel = await build_panel(
                    session, symbols, horizon=horizon, window=window, include_signals=True
                )
            sectors = await _sector_map(panel.symbols)
            # Save PCA artifact alongside other h{N} artifacts when embedding features were fitted
            if panel.pca is not None:
                from joblib import dump as _jdump
                pca_path = _artifact_root() / f"pca_h{horizon}.joblib"
                pca_path.parent.mkdir(parents=True, exist_ok=True)
                _jdump(panel.pca, pca_path)
                log.info("Saved PCA artifact -> %s", pca_path)
            if not manifest_features:
                manifest_features = _feature_profile(panel)
            summary["horizons"][horizon] = {
                "rows": panel.meta["rows"],
                "symbols": len(panel.symbols),
                "feature_count": panel.meta.get("feature_count"),
                "news_coverage": panel.meta.get("news_coverage"),
                "news_features_excluded": panel.meta.get("news_features_excluded"),
                "split": panel.meta.get("split"),
                "sectors": sectors,
            }
            results: dict[str, dict] = {}
            artifacts: dict[str, str] = {}
            val_preds: dict[str, np.ndarray] = {}
            test_preds: dict[str, np.ndarray] = {}

            tabular_runners = (
                (_train_ridge, "ridge"),
                (_train_lightgbm, "lightgbm"),
                (_train_histgb, "histgb"),
                (_train_extratrees, "extratrees"),
            )
            for runner, arch in tabular_runners:
                try:
                    val_metrics, test_metrics, path, val_pred, test_pred = runner(
                        panel, target=target, tune_hyperparams=tune_hyperparams
                    )
                    results[arch] = {"val": val_metrics, "test": test_metrics}
                    artifacts[arch] = str(path)
                    val_preds[arch] = val_pred
                    test_preds[arch] = test_pred
                    await _register_run(
                        arch, horizon, results[arch], path, _fingerprint(panel, arch, horizon), device, universe
                    )
                except Exception as exc:  # pragma: no cover
                    log.warning("%s failed for h%d: %s", arch, horizon, exc)
                    results[arch] = {"error": str(exc)}
                step += 1
                _update_job_sync(job_id, (step / total_steps) * 100, f"h{horizon} · {arch} complete")

            # Compute OOF predictions for ensemble weight scoring (best-effort)
            oof_pred_map: dict[str, tuple[np.ndarray, np.ndarray]] = {}
            for runner, arch in tabular_runners:
                if arch not in val_preds:
                    continue
                try:
                    oof_p, oof_a, oof_f = _oof_preds(panel, runner, target)
                    if len(oof_p) > 0:
                        oof_pred_map[arch] = (oof_p, oof_a, oof_f)
                        log.debug("OOF computed for %s h%d: n=%d", arch, horizon, len(oof_p))
                except Exception as exc:
                    log.debug("OOF skipped for %s h%d: %s", arch, horizon, exc)

            def progress(value: float, message: str, _h=horizon, _step=step) -> None:
                base = (_step / total_steps) * 100
                span = (1 / total_steps) * 100
                _update_job_sync(
                    job_id,
                    progress=min(99.0, base + value * span),
                    message=f"h{_h} · {message}",
                )

            for arch in (("patchtst", "moderntcn") if include_torch else ()):
                try:
                    val_metrics, test_metrics, val_pred, test_pred, path = _train_torch(
                        arch,
                        panel,
                        device,
                        epochs,
                        batch_size,
                        lr,
                        progress=progress,
                        progress_span=(0.0, 0.85),
                        target=target,
                    )
                    results[arch] = {"val": val_metrics, "test": test_metrics}
                    artifacts[arch] = str(path)
                    val_preds[arch] = val_pred
                    test_preds[arch] = test_pred
                    await _register_run(
                        arch, horizon, results[arch], path, _fingerprint(panel, arch, horizon), device, universe
                    )
                except Exception as exc:  # pragma: no cover
                    log.warning("%s failed for h%d: %s", arch, horizon, exc)
                    results[arch] = {"error": str(exc)}
                step += 1

            chronos_metrics: dict[str, float] = {}
            if include_chronos:
                try:
                    chronos_metrics = _evaluate_chronos(panel)
                    if chronos_metrics:
                        results["chronos"] = {"val": chronos_metrics}
                except Exception as exc:  # pragma: no cover
                    log.info("Chronos eval failed: %s", exc)
            step += 1

            y_val = TabularSet(panel, "val", target=target).y
            y_test = TabularSet(panel, "test", target=target).y
            selection = _select_ensemble(
                val_preds,
                test_preds,
                y_val,
                y_test,
                oof_preds=oof_pred_map if oof_pred_map else None,
            )
            weights = selection.get("weights") or {"baseline": 1.0}
            ensemble = {
                "horizon": horizon,
                "version": version,
                "selection": selection.get("selection", "baseline"),
                "target": target,
                "weights": weights,
                "guard": selection.get("guard"),
                "preferred_torch": selection.get("preferred_torch"),
                "metrics": {arch: payload for arch, payload in results.items()},
                "ensemble": {
                    "val": selection.get("val", {}),
                    "test": selection.get("test", {}),
                },
                "candidates": selection.get("candidates", {}),
                "stacking": selection.get("stacking"),
                "baselines": selection.get("baselines", {}),
                "artifacts": artifacts,
                "device": device,
                "window": window,
                "feature_count": panel.meta.get("feature_count"),
                "news_coverage": panel.meta.get("news_coverage"),
                "news_features_excluded": panel.meta.get("news_features_excluded"),
                "feature_coverage": panel.meta.get("feature_coverage"),
                "split": panel.meta.get("split"),
                "sectors": sectors,
            }
            test_set = TabularSet(panel, "test")
            absolute_test = TabularSet(panel, "test", target="absolute")
            blended = _blend(test_preds, weights)
            slices = _slice_metrics(
                [panel.dates[si][t] for si, t in test_set.pairs],
                blended,
                absolute_test.y,
            )
            ensemble["slices"] = slices
            calibration: dict[str, Any] = {}
            if target == "absolute" and len(val_preds) and len(weights):
                val_absolute = TabularSet(panel, "val", target="absolute")
                val_blend = _blend(val_preds, weights)
                calibration = conformal_calibration(
                    val_blend,
                    val_absolute.y,
                    blended,
                    absolute_test.y,
                    coverage=0.8,
                )
            ensemble["calibration"] = calibration

            # Blended feature importance across ensemble members (weighted by arch weight)
            blended_importance: dict[str, float] = {}
            for arch, arch_weight in weights.items():
                try:
                    arch_meta = registry.arch_meta(arch, horizon) or {}
                    arch_imp = arch_meta.get("feature_importance") or {}
                    total_imp = sum(arch_imp.values()) or 1.0
                    for col, imp in arch_imp.items():
                        blended_importance[col] = blended_importance.get(col, 0.0) + (imp / total_imp) * float(arch_weight)
                except Exception:
                    pass
            if blended_importance:
                # Normalize and keep top-50 for the JSON
                top50 = sorted(blended_importance.items(), key=lambda kv: kv[1], reverse=True)[:50]
                ensemble["feature_importance"] = {k: round(v, 6) for k, v in top50}

            evaluation = evaluation_report(
                blended,
                absolute_test.y,
                [panel.dates[si][t] for si, t in test_set.pairs],
                test_set.groups,
                horizon=horizon,
                sectors=sectors,
                interval_half_width=float(calibration.get("half_width") or 0.0) or None,
            )
            ensemble["evaluation"] = evaluation
            (run_root / f"ensemble_h{horizon}.json").write_text(json.dumps(ensemble, indent=2))
            trained_ensembles[int(horizon)] = ensemble
            summary["horizons"][horizon].update(
                {
                    "results": results,
                    "target": target,
                    "weights": weights,
                    "selection": selection.get("selection"),
                    "guard": selection.get("guard"),
                    "ensemble": ensemble["ensemble"],
                    "slices": slices,
                    "evaluation": evaluation,
                    "sectors": sectors,
                }
            )

        promotion = finalize_version(
            run_root,
            trained_ensembles,
            config=config,
            feature_profile=manifest_features,
            symbols=symbols,
        )
        summary["promotion"] = promotion

        if promotion["promoted"]:
            async with SessionLocal() as session:
                await session.execute(delete(PredictionCache))
                await session.commit()
            message = f"Training complete · promoted {version}"
        else:
            message = f"Training complete · {version} not promoted: " + "; ".join(promotion["reasons"])

        await _update_job(
            job_id,
            status="done",
            progress=100,
            message=message[:500],
            finished_at=utcnow(),
        )
        return summary
    except Exception as exc:  # pragma: no cover
        log.exception("Training job %s failed", job_id)
        await _update_job(
            job_id, status="failed", message=str(exc)[:500], finished_at=utcnow(), progress=100
        )
        raise
    finally:
        _RUN_ROOT = None


def _feature_profile(panel: Panel) -> dict[str, Any]:
    """Feature columns + raw-scale decile profile of the training rows (for PSI drift)."""
    from app.ml.versioning import feature_quantiles

    try:
        train = TabularSet(panel, "train")
        raw = train.x.astype(np.float64) * panel.std.astype(np.float64) + panel.mean.astype(np.float64)
        return {
            "feature_cols": list(panel.feature_cols),
            "feature_quantiles": feature_quantiles(raw, list(panel.feature_cols)),
        }
    except Exception as exc:  # pragma: no cover
        log.debug("Feature profile failed: %s", exc)
        return {"feature_cols": list(panel.feature_cols), "feature_quantiles": {}}


def finalize_version(
    run_root: Path,
    trained: dict[int, dict[str, Any]],
    *,
    config: dict[str, Any] | None = None,
    feature_profile: dict[str, Any] | None = None,
    symbols: list[str] | None = None,
) -> dict[str, Any]:
    """Complete a versioned run: carry forward untrained horizons from the incumbent, write
    the manifest, apply the promotion gate, atomically promote, prune old versions."""
    from app.ml import versioning

    version = run_root.name
    incumbent_root, incumbent_version, _problems = versioning.resolve()
    has_incumbent = incumbent_version != versioning.LEGACY or versioning.legacy_available()
    incumbent: dict[int, dict[str, Any] | None] = {}
    for horizon in trained:
        path = incumbent_root / f"ensemble_h{horizon}.json"
        try:
            incumbent[horizon] = json.loads(path.read_text()) if has_incumbent and path.exists() else None
        except Exception:
            incumbent[horizon] = None

    # Per-horizon gate: horizons that pass go live; failing horizons are dropped from this
    # version and (when the incumbent has them) served from the incumbent's artifacts instead.
    horizon_reasons = {h: versioning.horizon_gate(h, e, incumbent.get(h)) for h, e in trained.items()}
    # Test IC is only comparable when both runs were scored on (nearly) the same stocks: a
    # 10-symbol experiment must not replace a model trained and tested on the full universe.
    universe = sorted({str(s).upper() for s in (symbols or [])})
    incumbent_universe = (
        versioning.manifest_universe(versioning.read_manifest(incumbent_version))
        if has_incumbent and incumbent_version != versioning.LEGACY
        else []
    )
    comparable, coverage = versioning.universe_comparable(universe, incumbent_universe)
    if not comparable:
        note = (
            f"trained on {len(universe)} symbols covering {coverage:.0%} of the live model's "
            f"{len(incumbent_universe)}; test IC not comparable (serve it manually if intended)"
        )
        horizon_reasons = {h: [*r, f"h{h}: {note}"] for h, r in horizon_reasons.items()}
    passed = sorted(h for h, r in horizon_reasons.items() if not r)
    failed = sorted(h for h, r in horizon_reasons.items() if r)
    for horizon in failed:
        versioning.drop_horizon(run_root, horizon)

    carried: list[int] = []
    if has_incumbent:
        others = sorted(
            int(p.stem.split("_h")[-1])
            for p in incumbent_root.glob("ensemble_h*.json")
            if p.stem.split("_h")[-1].isdigit() and int(p.stem.split("_h")[-1]) not in passed
        )
        carried = versioning.copy_forward(incumbent_root, run_root, others)

    ok = bool(passed)
    reasons = [reason for h in failed for reason in horizon_reasons[h]]
    if not trained:
        reasons = ["no horizons trained"]
    promotion = {
        "promoted": ok,
        "partial": ok and bool(failed),
        "promoted_horizons": passed,
        "rejected_horizons": failed,
        "horizons": {
            str(h): {"promoted": not r, "reasons": r} for h, r in sorted(horizon_reasons.items())
        },
        "reasons": reasons,
        "incumbent": incumbent_version if has_incumbent else None,
        "carried_forward": carried,
        "decided_at": utcnow().isoformat(),
    }
    profile = feature_profile or {}
    versioning.write_manifest(
        run_root,
        config=config or {},
        horizons=sorted(set(passed) | set(carried)),
        trained_horizons=sorted(trained),
        universe_symbols=universe,
        feature_cols=profile.get("feature_cols") or [],
        feature_quantiles=profile.get("feature_quantiles") or {},
        metrics={
            str(h): {
                "selection": e.get("selection"),
                "weights": e.get("weights"),
                "ensemble": e.get("ensemble"),
                "baselines": e.get("baselines"),
                "incumbent_test_ic": ((incumbent.get(h) or {}).get("ensemble") or {}).get("test", {}).get("ic"),
            }
            for h, e in trained.items()
        },
        promotion=promotion,
    )
    if ok:
        versioning.promote(
            version, reason="promoted" if not failed else f"partial: h{','.join(map(str, passed))}"
        )
        log.info("Promoted model version %s (horizons %s; rejected %s)", version, passed, failed)
    else:
        log.warning("Model version %s not promoted: %s", version, reasons)
    try:
        promotion["pruned"] = versioning.prune()
    except Exception as exc:  # pragma: no cover
        log.debug("Version prune failed: %s", exc)
    return promotion


def run_training_sync(job_id: str, config: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(run_training(job_id, config))


def mark_job_failed_sync(job_id: str, message: str) -> None:
    """Mark a job failed unless it already reached a terminal state (used after a crash)."""
    import sqlite3

    try:
        with sqlite3.connect(_db_path(), timeout=10) as conn:
            conn.execute(
                "UPDATE training_jobs SET status = 'failed', message = ?, finished_at = ?, progress = 100 "
                "WHERE id = ? AND status IN ('queued', 'running', 'pending')",
                (message[:500], utcnow().strftime("%Y-%m-%d %H:%M:%S.%f"), job_id),
            )
            conn.commit()
    except Exception as exc:  # pragma: no cover
        log.warning("Could not mark job %s failed: %s", job_id, exc)


def train_process_entry(job_id: str, config: dict[str, Any]) -> None:
    """Entry point for the training child process spawned by the ML worker."""
    import logging as _logging
    import os

    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    _logging.basicConfig(level=_logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        run_training_sync(job_id, config)
    except Exception:
        log.exception("Training job %s failed", job_id)
        raise SystemExit(1)
