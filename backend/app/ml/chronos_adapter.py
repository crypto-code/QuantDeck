from __future__ import annotations

import logging
import os
import threading

import numpy as np

from app.config import settings
from app.ml.device import pick_device

log = logging.getLogger(__name__)

_pipeline = None
_lock = threading.Lock()
_failed = False


def available() -> bool:
    if not settings.enable_chronos or _failed:
        return False
    if _pipeline is not None:
        return True
    return bool(os.environ.get("ALPHASCOPE_CHRONOS_READY"))


def load_pipeline(force_download: bool = False):
    global _pipeline, _failed
    if _pipeline is not None:
        return _pipeline
    if not settings.enable_chronos:
        return None
    if _failed and not force_download:
        return None
    with _lock:
        if _pipeline is not None:
            return _pipeline
        try:
            import torch
            from chronos import BaseChronosPipeline

            device = pick_device()
            dtype = torch.float32
            log.info("Loading Chronos model %s on %s", settings.chronos_model, device)
            _pipeline = BaseChronosPipeline.from_pretrained(
                settings.chronos_model,
                device_map=device,
                torch_dtype=dtype,
            )
            os.environ["ALPHASCOPE_CHRONOS_READY"] = "1"
            log.info("Chronos ready")
        except Exception as exc:  # pragma: no cover
            log.warning("Chronos load failed: %s", exc)
            _failed = True
            _pipeline = None
        return _pipeline


def forecast_closes(closes: np.ndarray, horizon: int, quantiles: tuple[float, ...] = (0.1, 0.5, 0.9)) -> dict:
    pipeline = load_pipeline()
    if pipeline is None or len(closes) < 32:
        return {}
    try:
        import torch

        context = torch.tensor(np.asarray(closes, dtype=np.float32)).unsqueeze(0)
        levels = list(quantiles)
        forecast = pipeline.predict_quantiles(
            context,
            prediction_length=horizon,
            quantile_levels=levels,
        )
        if isinstance(forecast, tuple):
            forecast = list(forecast[0])
        paths = []
        for item in forecast:
            tensor = item[0] if isinstance(item, (tuple, list)) else item
            paths.append(np.asarray(tensor.detach().cpu().numpy() if hasattr(tensor, "detach") else tensor).reshape(-1))
        last = float(closes[-1])
        if not paths or last <= 0:
            return {}
        median = paths[len(paths) // 2]
        return {
            "median_return": float(median[-1] / last - 1.0),
            "q10_return": float(paths[0][-1] / last - 1.0),
            "q90_return": float(paths[-1][-1] / last - 1.0),
            "path_median": [float(v) for v in median[:horizon]],
        }
    except Exception as exc:  # pragma: no cover
        log.info("Chronos forecast failed: %s", exc)
        return {}


def status() -> dict:
    return {
        "enabled": settings.enable_chronos,
        "loaded": _pipeline is not None,
        "failed": _failed,
        "model": settings.chronos_model,
    }
