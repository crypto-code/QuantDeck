"""Stacked ensemble weights from out-of-fold predictions.

Per-fold non-negative least squares gives one weight vector per OOF fold; the mean is then
shrunk toward equal weights in proportion to how unstable the weights were across folds,
small weights are dropped and large ones capped so no single model dominates.
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np

log = logging.getLogger(__name__)


def _clean(values: np.ndarray) -> np.ndarray:
    return np.nan_to_num(np.asarray(values, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)


def fold_nnls_weights(
    oof: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    names: list[str] | None = None,
    min_rows: int = 20,
) -> list[dict[str, float]]:
    """One normalized NNLS weight vector per OOF fold.

    ``oof`` maps model name -> (pred, actual, fold_id). Rows of the same fold are aligned
    across models (they come from the same TabularSet), so a fold is used only for models
    whose fold slice has the same length as the reference actuals.
    """
    from scipy.optimize import nnls

    names = [n for n in (names or list(oof)) if n in oof and len(oof[n]) >= 3]
    if not names:
        return []
    folds = sorted({int(f) for n in names for f in np.unique(np.asarray(oof[n][2]))})
    output: list[dict[str, float]] = []
    for fold in folds:
        columns: dict[str, np.ndarray] = {}
        actual: np.ndarray | None = None
        for name in names:
            pred, act, ids = (np.asarray(part) for part in oof[name][:3])
            mask = ids == fold
            if not mask.any():
                continue
            if actual is None:
                actual = _clean(act[mask])
            if int(mask.sum()) != len(actual):
                continue
            columns[name] = _clean(pred[mask])
        if actual is None or not columns or len(actual) < min_rows:
            continue
        members = list(columns)
        try:
            coef, _ = nnls(np.column_stack([columns[m] for m in members]), actual)
        except Exception as exc:  # pragma: no cover
            log.debug("NNLS failed for fold %s: %s", fold, exc)
            continue
        total = float(coef.sum())
        if total <= 0 or not np.isfinite(total):
            continue
        weights = {name: 0.0 for name in names}
        weights.update({m: float(c) / total for m, c in zip(members, coef)})
        output.append(weights)
    return output


def _cap_and_renormalize(weights: dict[str, float], max_w: float, max_iter: int = 50) -> dict[str, float]:
    active = {k: v for k, v in weights.items() if v > 0}
    if not active:
        return {}
    if len(active) * max_w < 1.0 - 1e-12:  # cap infeasible -> equal weights
        return {k: 1.0 / len(active) for k in active}
    current = {k: v / sum(active.values()) for k, v in active.items()}
    for _ in range(max_iter):
        over = {k for k, v in current.items() if v > max_w + 1e-12}
        if not over:
            break
        capped_total = max_w * len(over)
        free = {k: v for k, v in current.items() if k not in over}
        free_total = sum(free.values())
        remaining = 1.0 - capped_total
        current = {k: max_w for k in over}
        if free_total > 0:
            current.update({k: v / free_total * remaining for k, v in free.items()})
        else:
            current.update({k: remaining / max(1, len(free)) for k in free})
    return current


def shrink_and_cap(
    fold_weights: list[dict[str, float]],
    max_w: float = 0.5,
    min_w: float = 0.05,
) -> dict[str, Any]:
    """Shrink mean fold weights toward equal, drop tiny weights, cap large ones.

    λ = clip(mean_i std_f(w_if) / mean_i mean_f(w_if), 0, 1): 0 when every fold agrees,
    -> 1 when weights swing as much as their own size. With a single fold there is no
    stability evidence, so λ defaults to 0.5.
    """
    names = sorted({name for weights in fold_weights for name in weights})
    if not names:
        return {"weights": {}, "lambda": None, "mean_weights": {}, "folds": 0}
    matrix = np.array([[float(w.get(name, 0.0)) for name in names] for w in fold_weights], dtype=np.float64)
    sums = matrix.sum(axis=1, keepdims=True)
    matrix = np.divide(matrix, sums, out=np.zeros_like(matrix), where=sums > 0)
    mean = matrix.mean(axis=0)
    if len(matrix) < 2:
        lam = 0.5
    else:
        mean_weight = float(mean.mean())
        instability = float(matrix.std(axis=0, ddof=0).mean())
        lam = float(np.clip(instability / mean_weight, 0.0, 1.0)) if mean_weight > 0 else 1.0
    equal = np.full(len(names), 1.0 / len(names))
    shrunk = (1 - lam) * mean + lam * equal
    kept = {name: float(w) for name, w in zip(names, shrunk) if w >= min_w}
    if not kept:
        best = int(np.argmax(shrunk))
        kept = {names[best]: 1.0}
    final = _cap_and_renormalize(kept, max_w)
    return {
        "weights": {k: round(v, 6) for k, v in final.items()},
        "lambda": round(lam, 6),
        "mean_weights": {name: round(float(w), 6) for name, w in zip(names, mean)},
        "shrunk_weights": {name: round(float(w), 6) for name, w in zip(names, shrunk)},
        "folds": int(len(matrix)),
        "max_w": max_w,
        "min_w": min_w,
    }
