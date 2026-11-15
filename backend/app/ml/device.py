from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")


def torch_available() -> bool:
    try:
        import torch  # noqa: F401

        return True
    except Exception:  # pragma: no cover
        return False


def pick_device(preference: str = "auto") -> str:
    try:
        import torch
    except Exception:  # pragma: no cover
        return "cpu"
    pref = (preference or "auto").lower()
    if pref in ("cpu",):
        return "cpu"
    if pref in ("cuda", "gpu") and torch.cuda.is_available():
        return "cuda"
    if pref in ("mps", "metal") or pref == "auto":
        if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


def device_report() -> dict:
    info = {"torch": None, "device": "cpu", "mps": False, "cuda": False, "threads": None}
    try:
        import torch

        info["torch"] = torch.__version__
        info["mps"] = bool(
            getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available()
        )
        info["cuda"] = bool(torch.cuda.is_available())
        info["threads"] = torch.get_num_threads()
        info["device"] = pick_device(os.environ.get("ALPHASCOPE_DEVICE", "auto"))
    except Exception as exc:  # pragma: no cover
        info["error"] = str(exc)
    return info


def configure_threads(threads: int = 4) -> None:
    try:
        import torch

        torch.set_num_threads(max(1, threads))
    except Exception:  # pragma: no cover
        pass


def warmup() -> str:
    try:
        import torch

        device = pick_device()
        x = torch.randn(256, 256, device=device)
        _ = x @ x
        if device == "mps":
            torch.mps.synchronize()
        return device
    except Exception as exc:  # pragma: no cover
        log.debug("Warmup failed: %s", exc)
        return "cpu"
