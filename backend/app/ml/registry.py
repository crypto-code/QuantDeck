from __future__ import annotations

import json
import logging
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from app.config import settings

log = logging.getLogger(__name__)

_cache: dict[tuple[str, int], dict[str, Any]] = {}
_load_lock = threading.Lock()
TORCH_LOCK = threading.RLock()


def ensemble_meta(horizon: int) -> dict[str, Any] | None:
    path = settings.model_dir / f"ensemble_h{horizon}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def arch_meta(arch: str, horizon: int) -> dict[str, Any] | None:
    path = settings.model_dir / arch / f"h{horizon}" / "meta.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def _load_torch(arch: str, horizon: int):
    import torch

    from app.ml.device import pick_device
    from app.ml.models_moderntcn import ModernTCN
    from app.ml.models_patchtst import PatchTST

    meta = arch_meta(arch, horizon)
    path = settings.model_dir / arch / f"h{horizon}" / "model.pt"
    if meta is None or not path.exists():
        return None, None
    device = pick_device()
    with TORCH_LOCK:
        checkpoint = torch.load(path, map_location="cpu")
        if arch == "patchtst":
            model = PatchTST(n_features=checkpoint["n_features"], window=checkpoint["window"])
        else:
            model = ModernTCN(n_features=checkpoint["n_features"], window=checkpoint["window"])
        model.load_state_dict(checkpoint["state_dict"])
        model.to(device)
        model.eval()
    return model, {"meta": meta, "device": device}


def load_artifacts(horizon: int) -> dict[str, Any]:
    key = ("all", horizon)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    with _load_lock:
        cached = _cache.get(key)
        if cached is not None:
            return cached
        artifacts = _build_artifacts(horizon)
        _cache[key] = artifacts
        return artifacts


def _build_artifacts(horizon: int) -> dict[str, Any]:
    ensemble = ensemble_meta(horizon) or {}
    weights = ensemble.get("weights", {})
    artifacts: dict[str, Any] = {"ensemble": ensemble, "weights": weights, "models": {}}
    loaded: dict[str, Any] = {}

    def wanted(arch: str) -> bool:
        if not weights:
            return True
        try:
            return float(weights.get(arch, 0.0) or 0.0) > 0
        except (TypeError, ValueError):
            return True

    try:
        from joblib import load

        for arch in ("ridge", "histgb", "extratrees"):
            if not wanted(arch):
                continue
            artifact_path = settings.model_dir / arch / f"h{horizon}" / "model.joblib"
            if artifact_path.exists():
                try:
                    loaded[arch] = load(artifact_path)
                except Exception as exc:  # pragma: no cover
                    log.info("%s load failed: %s", arch, exc)
    except Exception as exc:  # pragma: no cover
        log.info("Scikit-learn artifact load failed: %s", exc)

    lgbm_path = settings.model_dir / "lightgbm" / f"h{horizon}" / "model.txt"
    if wanted("lightgbm") and lgbm_path.exists():
        try:
            import lightgbm as lgb

            loaded["lightgbm"] = lgb.Booster(model_file=str(lgbm_path))
        except Exception as exc:  # pragma: no cover
            log.info("LightGBM load failed: %s", exc)

    for arch in ("patchtst", "moderntcn"):
        if not wanted(arch):
            continue
        try:
            model, extra = _load_torch(arch, horizon)
            if model is not None:
                loaded[arch] = {"model": model, **extra}
        except Exception as exc:  # pragma: no cover
            log.info("%s load failed: %s", arch, exc)

    artifacts["models"] = loaded
    return artifacts


def clear_cache() -> None:
    _cache.clear()
