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
from app.ml.dataset import Panel, SequenceDataset, TabularSet, build_panel
from app.ml.device import configure_threads, pick_device
from app.models import ModelRun, PredictionCache, TrainingJob
from app.utils import utcnow

log = logging.getLogger(__name__)

ARCH_ORDER = ("ridge", "lightgbm", "histgb", "extratrees", "patchtst", "moderntcn")

Progress = Callable[[float, str], None]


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


def _model_dir(arch: str, horizon: int) -> Path:
    path = settings.model_dir / arch / f"h{horizon}"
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
) -> tuple[dict[str, float], dict[str, float], np.ndarray, np.ndarray, Path]:
    import torch
    from torch import nn
    from torch.utils.data import DataLoader

    from app.ml.models_moderntcn import ModernTCN
    from app.ml.models_patchtst import PatchTST

    train_ds = SequenceDataset(panel, "train")
    val_ds = SequenceDataset(panel, "val")
    test_ds = SequenceDataset(panel, "test")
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
    loss_fn = nn.HuberLoss(delta=1.0)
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
            for xb, yb in loader:
                xb = xb.to(device)
                yb = yb.to(device)
                out = model(xb)
                losses.append(float(loss_fn(out, yb).item()))
                preds.append(out.detach().cpu().numpy())
                actuals.append(yb.detach().cpu().numpy())
        if not preds:
            return float("inf"), np.array([]), np.array([])
        return float(np.mean(losses)), np.concatenate(preds) / 100.0, np.concatenate(actuals) / 100.0

    for epoch in range(epochs):
        model.train()
        for xb, yb in train_loader:
            xb = xb.to(device)
            yb = yb.to(device)
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(xb), yb)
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
        if bad_epochs >= 2:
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
        {"device": device, "epochs": epochs},
    )
    return val_metrics, test_metrics, val_pred, test_pred, path


def _fit_predict(model, train: TabularSet, val: TabularSet, test: TabularSet) -> tuple:
    model.fit(train.x, train.y)
    return model, model.predict(val.x), model.predict(test.x)


def _train_ridge(panel: Panel) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    from joblib import dump
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    train = TabularSet(panel, "train")
    val = TabularSet(panel, "val")
    test = TabularSet(panel, "test")
    if len(train) < 200:
        raise ValueError("Not enough rows for ridge")

    best_alpha = 1.0
    best_ic = -np.inf
    best_val = np.zeros(len(val.y), dtype=np.float32)
    for alpha in (0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0):
        candidate = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
        candidate.fit(train.x, train.y)
        pred = candidate.predict(val.x)
        ic = float(_metrics(pred, val.y)["ic"])
        if ic > best_ic:
            best_ic = ic
            best_alpha = alpha
            best_val = pred

    model = make_pipeline(StandardScaler(), Ridge(alpha=best_alpha))
    model, val_pred, test_pred = _fit_predict(model, train, val, test)
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("ridge", panel.horizon)
    dump(model, path / "model.joblib")
    _save_meta(
        "ridge",
        panel.horizon,
        panel,
        {"val": val_metrics, "test": test_metrics},
        {"alpha": best_alpha},
    )
    return val_metrics, test_metrics, path, val_pred, test_pred


def _train_lightgbm(panel: Panel) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    import lightgbm as lgb

    train = TabularSet(panel, "train")
    val = TabularSet(panel, "val")
    test = TabularSet(panel, "test")
    if len(train) < 200:
        raise ValueError("Not enough rows for lightgbm")
    model = lgb.LGBMRegressor(
        n_estimators=600,
        learning_rate=0.03,
        num_leaves=31,
        min_child_samples=60,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        reg_lambda=1.0,
        n_jobs=1,
        verbose=-1,
        random_state=42,
    )
    model.fit(
        train.x,
        train.y,
        eval_set=[(val.x, val.y)],
        callbacks=[lgb.early_stopping(50, verbose=False)],
    )
    val_pred = model.predict(val.x)
    test_pred = model.predict(test.x)
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("lightgbm", panel.horizon)
    model.booster_.save_model(str(path / "model.txt"))
    _save_meta(
        "lightgbm",
        panel.horizon,
        panel,
        {"val": val_metrics, "test": test_metrics},
        {"best_iteration": int(model.best_iteration_ or 0)},
    )
    return val_metrics, test_metrics, path, val_pred, test_pred


def _train_histgb(panel: Panel) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    from joblib import dump
    from sklearn.ensemble import HistGradientBoostingRegressor

    train = TabularSet(panel, "train")
    val = TabularSet(panel, "val")
    test = TabularSet(panel, "test")
    if len(train) < 200:
        raise ValueError("Not enough rows for histgb")
    model = HistGradientBoostingRegressor(
        max_iter=350,
        learning_rate=0.05,
        max_leaf_nodes=31,
        min_samples_leaf=60,
        l2_regularization=1.0,
        max_features=0.8,
        early_stopping=False,
        random_state=42,
    )
    model, val_pred, test_pred = _fit_predict(model, train, val, test)
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("histgb", panel.horizon)
    dump(model, path / "model.joblib")
    _save_meta("histgb", panel.horizon, panel, {"val": val_metrics, "test": test_metrics}, {})
    return val_metrics, test_metrics, path, val_pred, test_pred


def _train_extratrees(panel: Panel) -> tuple[dict, dict, Path, np.ndarray, np.ndarray]:
    from joblib import dump
    from sklearn.ensemble import ExtraTreesRegressor

    train = TabularSet(panel, "train")
    val = TabularSet(panel, "val")
    test = TabularSet(panel, "test")
    if len(train) < 200:
        raise ValueError("Not enough rows for extratrees")
    model = ExtraTreesRegressor(
        n_estimators=300,
        max_depth=None,
        min_samples_leaf=50,
        max_features=0.6,
        n_jobs=1,
        random_state=42,
    )
    model, val_pred, test_pred = _fit_predict(model, train, val, test)
    val_metrics = _metrics(val_pred, val.y)
    test_metrics = _metrics(test_pred, test.y)
    path = _model_dir("extratrees", panel.horizon)
    dump(model, path / "model.joblib")
    _save_meta("extratrees", panel.horizon, panel, {"val": val_metrics, "test": test_metrics}, {})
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
) -> dict[str, Any]:
    names = [
        name
        for name in ARCH_ORDER
        if name in val_preds
        and name in test_preds
        and len(val_preds[name]) == len(y_val)
        and len(test_preds[name]) == len(y_test)
    ]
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

    def add(name: str, weights: dict[str, float]) -> None:
        normalized = _normalized(weights)
        if not normalized:
            return
        val_blend = _blend(clean_val, normalized)
        test_blend = _blend(clean_test, normalized)
        if len(val_blend) != len(yv) or len(test_blend) != len(yt):
            return
        candidates[name] = {
            "weights": normalized,
            "val": _metrics(val_blend, yv),
            "test": _metrics(test_blend, yt),
        }

    for name in names:
        add(f"single:{name}", {name: 1.0})

    add("equal", {name: 1.0 for name in names})

    ic_scores = {name: max(0.0, float(_metrics(clean_val[name], yv)["ic"])) for name in names}
    add("ic_weighted", ic_scores)

    rmse_scores = {
        name: 1.0 / max(1e-6, float(_metrics(clean_val[name], yv)["rmse"])) for name in names
    }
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

    def rank(entry: dict[str, Any]) -> tuple[float, float]:
        return (float(entry["val"].get("ic") or 0.0), -float(entry["val"].get("rmse") or 0.0))

    selection = max(candidates, key=lambda name: rank(candidates[name]))
    chosen = candidates[selection]
    pruned = _normalized({name: value for name, value in chosen["weights"].items() if value >= 0.015})
    if pruned:
        chosen = {
            "weights": pruned,
            "val": _metrics(_blend(clean_val, pruned), yv),
            "test": _metrics(_blend(clean_test, pruned), yt),
        }
        candidates[selection] = chosen

    torch_archs = [name for name in names if name in ("patchtst", "moderntcn")]
    preferred_torch = None
    if torch_archs:
        preferred_torch = max(
            torch_archs, key=lambda name: float(_metrics(clean_val[name], yv)["ic"])
        )

    return {
        "selection": selection,
        "weights": chosen["weights"],
        "val": chosen["val"],
        "test": chosen["test"],
        "candidates": candidates,
        "preferred_torch": preferred_torch,
    }


def _evaluate_chronos(panel: Panel, max_samples: int = 24) -> dict[str, float]:
    try:
        from app.ml.chronos_adapter import forecast_closes
    except Exception as exc:  # pragma: no cover
        log.info("Chronos unavailable: %s", exc)
        return {}
    pairs = []
    val_end_map = {}
    for index, (train_end, val_end, total) in enumerate(panel.splits):
        val_end_map[index] = (train_end, val_end)
        candidates = list(range(max(panel.window, train_end), val_end))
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
    device = pick_device(config.get("device", "auto"))
    configure_threads(4)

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

        summary: dict[str, Any] = {"horizons": {}, "device": device, "symbols": len(symbols)}
        total_steps = max(1, len(horizons) * 7)
        step = 0

        for horizon in horizons:
            async with SessionLocal() as session:
                panel = await build_panel(
                    session, symbols, horizon=horizon, window=window, include_signals=True
                )
            summary["horizons"][horizon] = {"rows": panel.meta["rows"], "symbols": len(panel.symbols)}
            results: dict[str, dict] = {}
            artifacts: dict[str, str] = {}
            val_preds: dict[str, np.ndarray] = {}
            test_preds: dict[str, np.ndarray] = {}

            for runner, arch in (
                (_train_ridge, "ridge"),
                (_train_lightgbm, "lightgbm"),
                (_train_histgb, "histgb"),
                (_train_extratrees, "extratrees"),
            ):
                try:
                    val_metrics, test_metrics, path, val_pred, test_pred = runner(panel)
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

            def progress(value: float, message: str, _h=horizon, _step=step) -> None:
                base = (_step / total_steps) * 100
                span = (1 / total_steps) * 100
                _update_job_sync(
                    job_id,
                    progress=min(99.0, base + value * span),
                    message=f"h{_h} · {message}",
                )

            for arch in ("patchtst", "moderntcn"):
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

            y_val = TabularSet(panel, "val").y
            y_test = TabularSet(panel, "test").y
            selection = _select_ensemble(val_preds, test_preds, y_val, y_test)
            weights = selection.get("weights") or {"baseline": 1.0}
            ensemble = {
                "horizon": horizon,
                "version": datetime.utcnow().strftime("%Y%m%d%H%M%S"),
                "selection": selection.get("selection", "baseline"),
                "weights": weights,
                "preferred_torch": selection.get("preferred_torch"),
                "metrics": {arch: payload for arch, payload in results.items()},
                "ensemble": {
                    "val": selection.get("val", {}),
                    "test": selection.get("test", {}),
                },
                "candidates": selection.get("candidates", {}),
                "artifacts": artifacts,
                "device": device,
                "window": window,
            }
            test_set = TabularSet(panel, "test")
            blended = _blend(test_preds, weights)
            slices = _slice_metrics(
                [panel.dates[si][t] for si, t in test_set.pairs],
                blended,
                y_test,
            )
            ensemble["slices"] = slices
            (settings.model_dir / f"ensemble_h{horizon}.json").write_text(
                json.dumps(ensemble, indent=2)
            )
            summary["horizons"][horizon].update(
                {
                    "results": results,
                    "weights": weights,
                    "selection": selection.get("selection"),
                    "ensemble": ensemble["ensemble"],
                    "slices": slices,
                }
            )

        async with SessionLocal() as session:
            await session.execute(
                delete(PredictionCache).where(PredictionCache.horizon.in_([int(h) for h in horizons]))
            )
            await session.commit()

        await _update_job(
            job_id,
            status="done",
            progress=100,
            message="Training complete",
            finished_at=utcnow(),
        )
        return summary
    except Exception as exc:  # pragma: no cover
        log.exception("Training job %s failed", job_id)
        await _update_job(
            job_id, status="failed", message=str(exc)[:500], finished_at=utcnow(), progress=100
        )
        raise


def run_training_sync(job_id: str, config: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(run_training(job_id, config))
