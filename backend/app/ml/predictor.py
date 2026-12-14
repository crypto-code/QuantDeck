from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.ml import registry
from app.ml import embedding_features, feature_pipeline
from app.ml.features import EMBEDDING_MISSING_FLAG, EMBEDDING_PCA_COLUMNS, EMB_RAW_DIM, MISSING_SUFFIX
from app.models import PredictionCache
from app.services.symbols import canonical
from app.utils import iso, utcnow

log = logging.getLogger(__name__)


def _baseline(featured: pd.DataFrame, horizon: int) -> dict[str, Any]:
    if featured is None or featured.empty or "close" not in featured.columns:
        return {
            "direction": "neutral",
            "expected_return": 0.0,
            "expected_price": 0.0,
            "confidence": 0.3,
            "model_version": "baseline",
            "models": {},
            "drivers": [],
            "quantiles": {},
            "notes": "No price history available",
        }
    close = pd.to_numeric(featured["close"], errors="coerce").dropna()
    if len(close) < 30:
        return {
            "direction": "neutral",
            "expected_return": 0.0,
            "expected_price": float(close.iloc[-1]) if len(close) else 0.0,
            "confidence": 0.3,
            "model_version": "baseline",
            "models": {},
            "drivers": [],
            "quantiles": {},
            "notes": "Insufficient history for model prediction",
        }
    returns = close.pct_change()
    vol = float(returns.tail(60).std() * np.sqrt(252))
    momentum = float(close.iloc[-1] / close.iloc[-21] - 1) if len(close) > 21 else 0.0
    drift = float(np.clip(0.12 * momentum, -0.06, 0.06) * (horizon / 20.0))
    sigma_h = max(1e-4, vol * np.sqrt(horizon / 252.0))
    last = float(close.iloc[-1])
    confidence = float(np.clip(0.35 + abs(drift) / (3 * sigma_h), 0.3, 0.6))
    return {
        "direction": "up" if drift > 0.001 else ("down" if drift < -0.001 else "neutral"),
        "expected_return": round(drift, 6),
        "expected_price": round(last * (1 + drift), 4),
        "confidence": round(confidence, 3),
        "model_version": "baseline",
        "models": {"baseline": round(drift, 6)},
        "drivers": [],
        "quantiles": {
            "q10": round(drift - 1.28 * sigma_h, 6),
            "q50": round(drift, 6),
            "q90": round(drift + 1.28 * sigma_h, 6),
        },
        "volatility": round(vol, 4),
        "notes": "Statistical baseline (momentum + volatility). Train models for a full forecast.",
    }


def _arch_vector(featured: pd.DataFrame, meta: dict) -> np.ndarray | None:
    cols = meta.get("feature_cols") or []
    mean = np.asarray(meta.get("mean") or [], dtype=np.float32)
    std = np.asarray(meta.get("std") or [], dtype=np.float32)
    if not cols or len(mean) != len(cols) or len(std) != len(cols):
        return None
    # `featured` comes from feature_pipeline (already filled/clipped like training). Columns a
    # model expects but the frame lacks are neutral: 0 for values, 1 ("missing") for flags.
    values = np.empty((len(featured), len(cols)), dtype=np.float32)
    for index, column in enumerate(cols):
        if column in featured.columns:
            values[:, index] = pd.to_numeric(featured[column], errors="coerce").fillna(0.0).to_numpy(
                dtype=np.float32
            )
        else:
            values[:, index] = 1.0 if column.endswith(MISSING_SUFFIX) else 0.0
    std = np.where(std < 1e-6, 1.0, std)
    return np.clip((values - mean) / std, -8, 8)


def _run_torch_model(entry: dict, matrix: np.ndarray, window: int) -> float | None:
    try:
        import torch

        model = entry["model"]
        device = entry.get("device", "cpu")
        if len(matrix) < window:
            pad = np.zeros((window - len(matrix), matrix.shape[1]), dtype=np.float32)
            matrix = np.vstack([pad, matrix])
        window_values = matrix[-window:]
        with registry.TORCH_LOCK:
            tensor = torch.from_numpy(window_values).unsqueeze(0).to(device)
            with torch.no_grad():
                out = model(tensor).detach().cpu().numpy().reshape(-1)
        return float(out[0]) / 100.0
    except Exception as exc:  # pragma: no cover
        log.info("Torch prediction failed: %s", exc)
        return None


def _shap_tree(model: object, vector: np.ndarray) -> np.ndarray | None:
    """Return per-feature SHAP values (shape: n_features) for the last row via TreeExplainer."""
    try:
        import shap as _shap  # optional dep; lazy import to avoid overhead when unused
        explainer = _shap.TreeExplainer(model, feature_perturbation="tree_path_dependent")
        values = explainer.shap_values(vector[-1:], check_additivity=False)
        # For multi-output models shap returns a list; take first output
        if isinstance(values, list):
            values = values[0]
        return np.asarray(values, dtype=np.float64).ravel()
    except Exception as exc:
        log.debug("TreeExplainer failed: %s", exc)
        return None


def _shap_gradient(entry: dict, matrix: np.ndarray) -> np.ndarray | None:
    """Return per-feature gradient saliency for PatchTST / ModernTCN (input x grad)."""
    try:
        import torch
        model = entry["model"]
        device = entry.get("device", "cpu")
        window = int((entry.get("meta") or {}).get("window") or 96)
        if len(matrix) < window:
            pad = np.zeros((window - len(matrix), matrix.shape[1]), dtype=np.float32)
            matrix = np.vstack([pad, matrix])
        seq = torch.from_numpy(matrix[-window:]).unsqueeze(0).to(device).requires_grad_(True)
        with registry.TORCH_LOCK:
            out = model(seq)
        out.sum().backward()
        # grad shape: (1, window, n_features) -> mean(|input x grad|) over time axis
        saliency = (seq.grad.abs() * seq.abs()).squeeze(0).mean(dim=0)
        return saliency.detach().cpu().numpy().astype(np.float64)
    except Exception as exc:
        log.debug("Gradient saliency failed: %s", exc)
        return None


def _drivers(
    artifacts: dict,
    featured: pd.DataFrame,
    horizon: int,
    limit: int = 10,
    weights: dict[str, float] | None = None,
) -> list[dict]:
    """Blended per-feature attribution across all ensemble members, weighted by arch weight."""
    models = artifacts.get("models", {})
    ens_weights = weights or artifacts.get("weights") or {}
    total_w = sum(float(ens_weights.get(a, 0.0)) for a in models) or 1.0

    # accumulate weighted contributions: feature_name -> weighted_shap_sum
    contributions: dict[str, float] = {}

    def _add(arch: str, shap_vec: np.ndarray | None, cols: list[str]) -> None:
        if shap_vec is None or len(shap_vec) != len(cols):
            return
        w = float(ens_weights.get(arch, 1.0 / max(len(models), 1))) / total_w
        for col, v in zip(cols, shap_vec):
            contributions[col] = contributions.get(col, 0.0) + float(v) * w

    # Ridge: coefficient x scaled value
    ridge = models.get("ridge")
    if ridge is not None:
        try:
            meta = registry.arch_meta("ridge", horizon)
            if meta and hasattr(ridge, "named_steps"):
                vector = _arch_vector(featured, meta)
                scaler = ridge.named_steps.get("standardscaler")
                reg = ridge.named_steps.get("ridge")
                if vector is not None and scaler is not None and reg is not None:
                    scaled = scaler.transform(vector[-1:])[0]
                    _add("ridge", (reg.coef_ * scaled).astype(np.float64), meta["feature_cols"])
        except Exception as exc:
            log.debug("Ridge drivers failed: %s", exc)

    # LightGBM: pred_contrib (native SHAP)
    lgbm = models.get("lightgbm")
    if lgbm is not None:
        try:
            meta = registry.arch_meta("lightgbm", horizon)
            vector = _arch_vector(featured, meta) if meta else None
            if vector is not None:
                contrib = np.asarray(lgbm.predict(vector[-1:], pred_contrib=True))[0][:-1]
                _add("lightgbm", (contrib / 100.0).astype(np.float64), meta["feature_cols"])
        except Exception as exc:
            log.debug("LightGBM drivers failed: %s", exc)

    # ExtraTrees + HistGB: SHAP TreeExplainer
    for arch in ("extratrees", "histgb"):
        model = models.get(arch)
        if model is None:
            continue
        try:
            meta = registry.arch_meta(arch, horizon)
            vector = _arch_vector(featured, meta) if meta else None
            if vector is not None:
                shap_vec = _shap_tree(model, vector)
                if meta:
                    _add(arch, shap_vec, meta["feature_cols"])
        except Exception as exc:
            log.debug("%s SHAP drivers failed: %s", arch, exc)

    # PatchTST / ModernTCN: gradient x input saliency
    for arch in ("patchtst", "moderntcn"):
        entry = models.get(arch)
        if entry is None:
            continue
        try:
            meta = entry.get("meta") or {}
            vector = _arch_vector(featured, meta)
            if vector is not None:
                shap_vec = _shap_gradient(entry, vector)
                if shap_vec is not None:
                    _add(arch, shap_vec, meta.get("feature_cols") or [])
        except Exception as exc:
            log.debug("%s saliency drivers failed: %s", arch, exc)

    if not contributions:
        return []
    ranked = sorted(contributions.items(), key=lambda kv: abs(kv[1]), reverse=True)[:limit]
    return [
        {"feature": name, "impact": round(value, 5), "value": _safe_value(featured, name)}
        for name, value in ranked
    ]


def _safe_value(featured: pd.DataFrame, column: str) -> float | None:
    try:
        value = float(pd.to_numeric(featured[column], errors="coerce").iloc[-1])
        return None if np.isnan(value) else round(value, 5)
    except Exception:
        return None


def predict_arrays(
    featured: pd.DataFrame,
    symbol: str,
    horizon: int,
    allow_chronos: bool = True,
) -> dict[str, Any]:
    if featured is None or featured.empty:
        return _baseline(pd.DataFrame({"close": []}), horizon)
    baseline = _baseline(featured, horizon)
    artifacts = registry.load_artifacts(horizon)
    models = artifacts.get("models", {})
    if not models:
        return baseline

    known_weights = artifacts.get("weights") or {}

    def wanted(arch: str) -> bool:
        if not known_weights:
            return True
        try:
            return float(known_weights.get(arch, 0.0) or 0.0) > 0
        except (TypeError, ValueError):
            return True

    predictions: dict[str, float] = {}
    for arch in ("patchtst", "moderntcn"):
        if not wanted(arch):
            continue
        entry = models.get(arch)
        if not entry:
            continue
        meta = entry["meta"]
        matrix = _arch_vector(featured, meta)
        if matrix is None:
            continue
        value = _run_torch_model(entry, matrix, int(meta.get("window") or 96))
        if value is not None and np.isfinite(value):
            predictions[arch] = value

    for arch in ("ridge", "lightgbm", "histgb", "extratrees"):
        if not wanted(arch):
            continue
        model = models.get(arch)
        if model is None:
            continue
        meta = registry.arch_meta(arch, horizon)
        if not meta:
            continue
        vector = _arch_vector(featured, meta)
        if vector is None:
            continue
        try:
            predictions[arch] = float(model.predict(vector[-1:])[0])
        except Exception as exc:  # pragma: no cover
            log.debug("%s predict failed: %s", arch, exc)

    chronos_payload: dict[str, float] = {}
    if allow_chronos and wanted("chronos"):
        try:
            from app.ml import chronos_adapter

            if chronos_adapter.available():
                closes = pd.to_numeric(featured["close"], errors="coerce").dropna().to_numpy(dtype=np.float32)
                chronos_payload = chronos_adapter.forecast_closes(closes[-512:], horizon)
                if chronos_payload.get("median_return") is not None:
                    predictions["chronos"] = float(chronos_payload["median_return"])
        except Exception as exc:  # pragma: no cover
            log.debug("Chronos predict failed: %s", exc)

    if not predictions:
        return baseline

    weights = artifacts.get("weights") or {}
    if weights:
        used = {
            arch: value
            for arch, value in predictions.items()
            if float(weights.get(arch, 0.0)) > 0
        }
    else:
        used = dict(predictions)
    if not used:
        return baseline
    total_weight = sum(float(weights.get(arch, 0.0)) for arch in used)
    if total_weight <= 0:
        weights = {arch: 1.0 / len(used) for arch in used}
    else:
        weights = {arch: float(weights.get(arch, 0.0)) / total_weight for arch in used}

    score = float(sum(used[arch] * weights.get(arch, 0.0) for arch in used))
    ensemble_meta = artifacts.get("ensemble") or {}
    target_mode = str(ensemble_meta.get("target") or "absolute")
    direction_score = score
    expected = score if target_mode == "absolute" else float(baseline.get("expected_return") or 0.0)
    close = pd.to_numeric(featured["close"], errors="coerce").dropna()
    last = float(close.iloc[-1]) if len(close) else baseline["expected_price"]
    vol = baseline.get("volatility") or 0.3
    sigma_h = max(1e-4, vol * np.sqrt(horizon / 252.0))

    selected = ensemble_meta.get("ensemble") or {}
    selected_metrics = selected.get("test") or selected.get("val") or {}
    rmse = float(selected_metrics.get("rmse") or 0.0) or sigma_h

    calibration = ensemble_meta.get("calibration") or {}
    conformal_width = float(calibration.get("half_width") or 0.0)
    if target_mode == "absolute" and conformal_width > 0:
        q10, q90 = expected - conformal_width, expected + conformal_width
    elif chronos_payload.get("q10_return") is not None and "chronos" in used:
        spread_low = chronos_payload["q10_return"] - chronos_payload["median_return"]
        spread_high = chronos_payload["q90_return"] - chronos_payload["median_return"]
        q10 = expected + spread_low
        q90 = expected + spread_high
    else:
        band = max(rmse, sigma_h) * 1.28
        q10, q90 = expected - band, expected + band

    confidence = float(np.clip(0.45 + abs(expected) / (3 * max(sigma_h, 1e-4)), 0.3, 0.88))
    version = ensemble_meta.get("version") or datetime.utcnow().strftime("%Y%m%d%H%M%S")

    return {
        "direction": "up" if direction_score > 0.0015 else ("down" if direction_score < -0.0015 else "neutral"),
        "expected_return": round(expected, 6),
        "expected_price": round(last * (1 + expected), 4),
        "confidence": round(confidence, 3),
        "model_version": f"ensemble-{version}",
        "target": target_mode,
        "models": {arch: round(value, 6) for arch, value in used.items()},
        "weights": {arch: round(value, 4) for arch, value in weights.items()},
        "ensemble": {
            "selection": ensemble_meta.get("selection", "weighted"),
            "validation": selected.get("val") or {},
            "test": selected.get("test") or {},
            "preferred_torch": ensemble_meta.get("preferred_torch"),
            "slices": ensemble_meta.get("slices", []),
        },
        "drivers": _drivers(artifacts, featured, horizon, weights=weights),
        "quantiles": {"q10": round(q10, 6), "q50": round(expected, 6), "q90": round(q90, 6)},
        "calibration": calibration,
        "volatility": round(vol, 4),
        "horizon_days": horizon,
        "disclaimer": "Research output, not investment advice.",
    }


MODEL_ARCHS = ("ridge", "lightgbm", "histgb", "extratrees", "patchtst", "moderntcn")


def _model_feature_groups(horizon: int | None) -> set[str] | None:
    """Extra-feature groups any saved model for `horizon` consumes (None horizon -> all)."""
    if horizon is None:
        return set(feature_pipeline.ALL_GROUPS)
    columns: list[str] = []
    for arch in MODEL_ARCHS:
        try:
            meta = registry.arch_meta(arch, int(horizon)) or {}
        except Exception:  # pragma: no cover
            meta = {}
        columns.extend(meta.get("feature_cols") or [])
    return feature_pipeline.groups_for_columns(columns)


async def _load_featured(
    session: AsyncSession,
    symbol: str,
    horizon: int | None = None,
    groups: set[str] | None = None,
) -> pd.DataFrame:
    """Serve-time features via the same pipeline as training (dataset.build_panel).

    Only extra blocks that a saved model actually uses are fetched (so no network for old
    models); the extra columns + `_missing` flags are always present.
    """
    if groups is None:
        groups = _model_feature_groups(horizon)
    return await feature_pipeline.load_feature_frame(session, canonical(symbol), 6, groups=groups or set())


def _inject_embedding_pca(
    featured: pd.DataFrame,
    pca: object,
    emb_frame: pd.DataFrame,
) -> pd.DataFrame:
    """Inject PCA-reduced embedding columns into `featured` for serving.

    Takes the last available embedding row (most recent day with news), transforms via
    the fitted PCA, and broadcasts those values across all rows of `featured`.  Rows
    before any news exist get the neutral (0.0) value and emb_missing=1.0.
    """
    if emb_frame.empty or pca is None:
        for col in EMBEDDING_PCA_COLUMNS:
            featured[col] = 0.0
        featured[EMBEDDING_MISSING_FLAG] = 1.0
        return featured

    # Align embedding frame to featured index; fill missing dates with NaN
    ef = emb_frame.reindex(featured.index)
    raw = ef[embedding_features.EMB_RAW_COLS].to_numpy(dtype=np.float32)
    missing = np.all(np.isnan(raw), axis=1)  # True where no news that day

    # Fill NaN rows with 0 for PCA (they'll be flagged via emb_missing)
    raw_filled = np.where(np.isnan(raw), 0.0, raw)
    pca_values = np.clip(pca.transform(raw_filled).astype(np.float32), -8, 8)

    for i, col in enumerate(EMBEDDING_PCA_COLUMNS):
        v = pca_values[:, i]
        v[missing] = 0.0
        featured[col] = v
    featured[EMBEDDING_MISSING_FLAG] = missing.astype(np.float32)
    return featured


async def predict_symbol(
    session: AsyncSession,
    symbol: str,
    horizon: int = 5,
    force: bool = False,
    allow_chronos: bool = True,
) -> dict[str, Any]:
    symbol = canonical(symbol)
    horizon = int(horizon)
    from sqlalchemy import select

    if not force:
        cached = (
            await session.execute(
                select(PredictionCache).where(
                    PredictionCache.symbol == symbol, PredictionCache.horizon == horizon
                )
            )
        ).scalar_one_or_none()
        if cached and cached.expires_at > utcnow():
            payload = dict(cached.payload_json)
            payload["cached"] = True
            return payload

    featured = await _load_featured(session, symbol, horizon)

    # Inject PCA-reduced embedding columns when a PCA artifact exists for this horizon
    pca = registry.load_pca(horizon)
    if pca is not None:
        try:
            emb_frame = await embedding_features.load_embedding_frame(session, symbol, years=6)
            featured = _inject_embedding_pca(featured, pca, emb_frame)
        except Exception as exc:
            log.debug("Embedding injection failed for %s h%d: %s", symbol, horizon, exc)

    payload = predict_arrays(featured, symbol, horizon, allow_chronos=allow_chronos)
    payload.update(
        {
            "symbol": symbol,
            "horizon": horizon,
            "as_of": iso(utcnow()),
            "cached": False,
        }
    )
    expires = utcnow() + timedelta(hours=settings.prediction_ttl_hours)
    stmt = sqlite_insert(PredictionCache).values(
        symbol=symbol,
        horizon=horizon,
        model_version=payload.get("model_version", ""),
        fingerprint=payload.get("model_version", ""),
        payload_json=payload,
        created_at=utcnow(),
        expires_at=expires,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["symbol", "horizon"],
        set_={
            "model_version": payload.get("model_version", ""),
            "fingerprint": payload.get("model_version", ""),
            "payload_json": payload,
            "created_at": utcnow(),
            "expires_at": expires,
        },
    )
    await session.execute(stmt)
    await session.commit()
    try:
        from app.ml import monitoring

        await monitoring.log_prediction(session, symbol, horizon, payload)
    except Exception as exc:  # monitoring must never break serving
        await session.rollback()
        log.warning("Prediction log failed for %s h%s: %s", symbol, horizon, exc)
    return payload
