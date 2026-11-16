"""Time-remaining estimate for training jobs.

Progress is not linear in time (feature building happens at ~1%, torch models are slower than
trees), so a pure progress-rate extrapolation is wild early on. Blend it with how long previous
runs of the same preset/horizons actually took, trusting the live rate more as progress grows.
"""
from __future__ import annotations

from statistics import median
from typing import Any

MIN_RATE_PROGRESS = 0.03  # below this the progress rate says almost nothing
MIN_RATE_ELAPSED = 30.0  # seconds


def estimate_eta(
    progress_pct: float | None,
    elapsed_s: float | None,
    history_s: list[float] | None = None,
) -> dict[str, Any]:
    """Return {eta_seconds, expected_total_seconds, eta_basis}.

    ``eta_basis`` is "history", "progress", "blended" or None when there is nothing to go on.
    """
    p = max(0.0, min(1.0, float(progress_pct or 0.0) / 100.0))
    elapsed = max(0.0, float(elapsed_s or 0.0))
    durations = [d for d in (history_s or []) if d and d > 0]
    hist_total = float(median(durations[:5])) if durations else None
    rate_total = elapsed / p if p >= MIN_RATE_PROGRESS and elapsed >= MIN_RATE_ELAPSED else None

    if hist_total is not None and rate_total is not None:
        total, basis = p * rate_total + (1 - p) * hist_total, "blended"
    elif rate_total is not None:
        total, basis = rate_total, "progress"
    elif hist_total is not None:
        total, basis = hist_total, "history"
    else:
        return {"eta_seconds": None, "expected_total_seconds": None, "eta_basis": None}

    total = max(total, elapsed)
    return {
        "eta_seconds": round(max(0.0, total - elapsed)),
        "expected_total_seconds": round(total),
        "eta_basis": basis,
    }
