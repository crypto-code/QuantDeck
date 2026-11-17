from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

import numpy as np

from app.config import settings

log = logging.getLogger(__name__)

_cache: dict[tuple[str, int], dict[str, Any]] = {}
_load_lock = threading.Lock()
TORCH_LOCK = threading.RLock()

# Resolved artifact root, keyed on (model_dir, current.json stamp) so a promotion/rollback made
# by another process (API vs worker) is picked up and the model cache dropped.
_root_lock = threading.RLock()
_root_state: dict[str, Any] = {"key": None, "root": None, "version": None, "problems": []}


def _resolve_root() -> tuple[Path, str]:
    from app.ml import versioning

    key = (str(settings.model_dir), versioning.current_stamp())
    with _root_lock:
        if _root_state["key"] == key and _root_state["root"] is not None:
            return _root_state["root"], _root_state["version"]
        root, version, problems = versioning.resolve()
        if _root_state["root"] is not None and _root_state["root"] != root:
            _cache.clear()
        _root_state.update({"key": key, "root": root, "version": version, "problems": problems})
        return root, version


def artifact_root() -> Path:
    """Directory holding ``ensemble_h<N>.json`` and ``<arch>/h<N>/`` for the live version."""
    return _resolve_root()[0]


def active_version() -> str:
    return _resolve_root()[1]


def root_problems() -> list[str]:
    _resolve_root()
    return list(_root_state.get("problems") or [])


def list_versions() -> dict[str, Any]:
    from app.ml import versioning

    payload = versioning.list_versions()
    payload["active"] = active_version()
    payload["problems"] = root_problems()
    return payload


def rollback(version: str | None = None) -> dict[str, Any]:
    """Point current.json at ``version`` (default: previous) and drop every cache."""
    from app.ml import versioning

    result = versioning.rollback(version)
    clear_cache()
    result["active"] = active_version()
    return result


def ensemble_meta(horizon: int) -> dict[str, Any] | None:
    path = artifact_root() / f"ensemble_h{horizon}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def arch_meta(arch: str, horizon: int) -> dict[str, Any] | None:
    path = artifact_root() / arch / f"h{horizon}" / "meta.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def load_pca(horizon: int) -> object | None:
    """Load the PCA artifact for `horizon`, or None when not present."""
    path = artifact_root() / f"pca_h{horizon}.joblib"
    if not path.exists():
        return None
    try:
        from joblib import load as _jload
        return _jload(path)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).debug("PCA load failed for h%d: %s", horizon, exc)
        return None


def _load_torch(arch: str, horizon: int):
    import torch

    from app.ml.device import pick_device
    from app.ml.models_moderntcn import ModernTCN
    from app.ml.models_patchtst import PatchTST

    meta = arch_meta(arch, horizon)
    path = artifact_root() / arch / f"h{horizon}" / "model.pt"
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
    artifact_root()  # refresh root first; a version change clears _cache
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
    root = artifact_root()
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
            artifact_path = root / arch / f"h{horizon}" / "model.joblib"
            if artifact_path.exists():
                try:
                    loaded[arch] = load(artifact_path)
                except Exception as exc:  # pragma: no cover
                    log.info("%s load failed: %s", arch, exc)
    except Exception as exc:  # pragma: no cover
        log.info("Scikit-learn artifact load failed: %s", exc)

    lgbm_path = root / "lightgbm" / f"h{horizon}" / "model.txt"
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
    artifacts["version"] = active_version()
    artifacts["root"] = str(root)
    return artifacts


def clear_cache() -> None:
    _cache.clear()
    with _root_lock:
        _root_state.update({"key": None, "root": None, "version": None, "problems": []})
