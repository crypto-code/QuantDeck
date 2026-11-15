from __future__ import annotations

import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

DEFAULT_COST_BPS = 7.5
DEFAULT_QUANTILE = 0.2


def _frame(
    pred: np.ndarray,
    actual: np.ndarray,
    dates: list[date],
    symbols: list[str],
) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "pred": np.asarray(pred, dtype=np.float64),
            "actual": np.asarray(actual, dtype=np.float64),
            "date": list(dates),
            "symbol": list(symbols),
        }
    )
    frame = frame.replace([np.inf, -np.inf], np.nan).dropna()
    return frame


def pooled_metrics(pred: np.ndarray, actual: np.ndarray) -> dict[str, float]:
    pred = np.asarray(pred, dtype=np.float64)
    actual = np.asarray(actual, dtype=np.float64)
    mask = np.isfinite(pred) & np.isfinite(actual)
    pred, actual = pred[mask], actual[mask]
    if len(pred) < 5:
        return {"ic": 0.0, "hit": 0.0, "mae": 0.0, "rmse": 0.0, "n": int(len(pred))}
    ic = float(pd.Series(pred).rank().corr(pd.Series(actual).rank()))
    return {
        "ic": 0.0 if np.isnan(ic) else round(ic, 4),
        "hit": round(float(np.mean(np.sign(pred) == np.sign(actual))), 4),
        "mae": round(float(np.mean(np.abs(pred - actual))), 6),
        "rmse": round(float(np.sqrt(np.mean((pred - actual) ** 2))), 6),
        "n": int(len(pred)),
    }


def daily_ic(frame: pd.DataFrame, min_obs: int = 5) -> pd.Series:
    if frame.empty:
        return pd.Series(dtype=float)

    def compute(group: pd.DataFrame) -> float:
        if len(group) < min_obs:
            return np.nan
        if group["pred"].nunique() < 2 or group["actual"].nunique() < 2:
            return np.nan
        return float(group["pred"].rank().corr(group["actual"].rank()))

    values = frame.groupby("date", sort=True).apply(compute, include_groups=False)
    return values.dropna()


def cross_sectional(frame: pd.DataFrame) -> dict[str, Any]:
    ics = daily_ic(frame)
    if ics.empty:
        return {"mean_ic": 0.0, "std_ic": 0.0, "icir": 0.0, "days": 0, "hit_rate": 0.0}
    std = float(ics.std(ddof=1)) if len(ics) > 1 else 0.0
    mean = float(ics.mean())
    return {
        "mean_ic": round(mean, 4),
        "std_ic": round(std, 4),
        "icir": round(mean / std, 4) if std > 0 else 0.0,
        "days": int(len(ics)),
        "hit_rate": round(float(np.mean(np.sign(frame["pred"]) == np.sign(frame["actual"]))), 4),
    }


def _long_short_series(
    frame: pd.DataFrame,
    quantile: float = DEFAULT_QUANTILE,
    cost_bps: float = DEFAULT_COST_BPS,
) -> tuple[np.ndarray, list[float]]:
    net: list[float] = []
    turnover: list[float] = []
    prev_long: set[str] = set()
    prev_short: set[str] = set()
    for _day, group in frame.groupby("date", sort=True):
        if len(group) < 5:
            continue
        size = max(1, int(round(len(group) * quantile)))
        ordered = group.sort_values("pred")
        short = ordered.head(size)
        long = ordered.tail(size)
        gross = float(long["actual"].mean() - short["actual"].mean())
        long_set = set(long["symbol"].astype(str))
        short_set = set(short["symbol"].astype(str))
        cost = 0.0
        if prev_long:
            long_turn = 1.0 - len(long_set & prev_long) / max(len(long_set), 1)
            short_turn = 1.0 - len(short_set & prev_short) / max(len(short_set), 1)
            turnover.append(0.5 * (long_turn + short_turn))
            cost = (long_turn + short_turn) * cost_bps / 10_000.0
        net.append(gross - cost)
        prev_long, prev_short = long_set, short_set
    return np.asarray(net, dtype=np.float64), turnover


def long_short(
    frame: pd.DataFrame,
    quantile: float = DEFAULT_QUANTILE,
    cost_bps: float = DEFAULT_COST_BPS,
) -> dict[str, Any]:
    net_arr, turnover = _long_short_series(frame, quantile, cost_bps)
    if len(net_arr) == 0:
        return {
            "mean_daily": 0.0,
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "turnover": 0.0,
            "days": 0,
        }
    mean_daily = float(np.mean(net_arr))
    std_daily = float(np.std(net_arr, ddof=1)) if len(net_arr) > 1 else 0.0
    equity = np.cumprod(1.0 + net_arr)
    peak = np.maximum.accumulate(equity)
    drawdown = (equity - peak) / peak if len(equity) else np.array([0.0])
    return {
        "mean_daily": round(mean_daily, 6),
        "annualized_return": round(mean_daily * 252, 4),
        "sharpe": round(mean_daily / std_daily * np.sqrt(252), 4) if std_daily > 0 else 0.0,
        "max_drawdown": round(float(drawdown.min()), 4),
        "turnover": round(float(np.mean(turnover)), 4) if turnover else 0.0,
        "days": int(len(net_arr)),
    }


def bootstrap_ci(
    values: np.ndarray,
    statistic=np.mean,
    samples: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    values = np.asarray(values, dtype=np.float64)
    values = values[np.isfinite(values)]
    if len(values) < 5:
        return {"mean": 0.0, "low": 0.0, "high": 0.0, "samples": 0}
    rng = np.random.default_rng(seed)
    draws = [float(statistic(rng.choice(values, size=len(values), replace=True))) for _ in range(samples)]
    return {
        "mean": round(float(statistic(values)), 6),
        "low": round(float(np.percentile(draws, 2.5)), 6),
        "high": round(float(np.percentile(draws, 97.5)), 6),
        "samples": samples,
    }


def calibration_table(frame: pd.DataFrame, bins: int = 5) -> list[dict[str, Any]]:
    if frame.empty or frame["pred"].nunique() < 2:
        return []
    tagged = frame.copy()
    try:
        tagged["bucket"] = pd.qcut(tagged["pred"], q=min(bins, tagged["pred"].nunique()), duplicates="drop")
    except ValueError:
        return []
    output: list[dict[str, Any]] = []
    for bucket, group in tagged.groupby("bucket", observed=True, sort=True):
        output.append(
            {
                "bucket": str(bucket),
                "pred_mean": round(float(group["pred"].mean()), 6),
                "actual_mean": round(float(group["actual"].mean()), 6),
                "count": int(len(group)),
            }
        )
    return output


def interval_coverage(
    pred: np.ndarray,
    actual: np.ndarray,
    half_width: float,
) -> dict[str, float]:
    pred = np.asarray(pred, dtype=np.float64)
    actual = np.asarray(actual, dtype=np.float64)
    mask = np.isfinite(pred) & np.isfinite(actual)
    pred, actual = pred[mask], actual[mask]
    if len(pred) == 0 or not np.isfinite(half_width) or half_width <= 0:
        return {"coverage": 0.0, "half_width": 0.0, "n": int(len(pred))}
    covered = np.abs(actual - pred) <= half_width
    return {
        "coverage": round(float(covered.mean()), 4),
        "half_width": round(float(half_width), 6),
        "n": int(len(pred)),
    }


def conformal_calibration(
    val_pred: np.ndarray,
    val_actual: np.ndarray,
    test_pred: np.ndarray,
    test_actual: np.ndarray,
    coverage: float = 0.8,
) -> dict[str, Any]:
    val_pred = np.asarray(val_pred, dtype=np.float64)
    val_actual = np.asarray(val_actual, dtype=np.float64)
    mask = np.isfinite(val_pred) & np.isfinite(val_actual)
    residuals = np.abs(val_actual[mask] - val_pred[mask])
    if len(residuals) < 20:
        return {"coverage_target": coverage, "half_width": 0.0, "val_n": int(len(residuals)), "test": {}}
    half_width = float(np.quantile(residuals, coverage, method="higher"))
    return {
        "coverage_target": coverage,
        "half_width": round(half_width, 6),
        "val_n": int(len(residuals)),
        "val_mean_residual": round(float(np.mean(residuals)), 6),
        "val_median_residual": round(float(np.median(residuals)), 6),
        "test": interval_coverage(test_pred, test_actual, half_width),
    }


def per_symbol(frame: pd.DataFrame, min_obs: int = 20) -> dict[str, dict[str, float]]:
    output: dict[str, dict[str, float]] = {}
    for symbol, group in frame.groupby("symbol", sort=True):
        if len(group) < min_obs:
            continue
        metrics = pooled_metrics(group["pred"].to_numpy(), group["actual"].to_numpy())
        output[str(symbol)] = metrics
    return output


def per_sector(
    frame: pd.DataFrame,
    sectors: dict[str, str] | None,
    min_obs: int = 20,
) -> dict[str, dict[str, float]]:
    if not sectors:
        return {}
    tagged = frame.copy()
    tagged["sector"] = tagged["symbol"].map(sectors).fillna("Unknown")
    output: dict[str, dict[str, float]] = {}
    for sector, group in tagged.groupby("sector", sort=True):
        if len(group) < min_obs:
            continue
        output[str(sector)] = pooled_metrics(group["pred"].to_numpy(), group["actual"].to_numpy())
    return output


def baselines(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {"equal_weight": {}, "random_walk": {}}
    daily = frame.groupby("date", sort=True)["actual"].mean()
    std = float(daily.std(ddof=1)) if len(daily) > 1 else 0.0
    return {
        "equal_weight": {
            "mean_daily": round(float(daily.mean()), 6),
            "annualized_return": round(float(daily.mean()) * 252, 4),
            "sharpe": round(float(daily.mean()) / std * np.sqrt(252), 4) if std > 0 else 0.0,
            "positive_rate": round(float((daily > 0).mean()), 4),
            "days": int(len(daily)),
        },
        "random_walk": {
            "mean_daily": 0.0,
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "positive_rate": 0.0,
            "days": int(len(daily)),
        },
    }


def evaluation_report(
    pred: np.ndarray,
    actual: np.ndarray,
    dates: list[date],
    symbols: list[str],
    *,
    horizon: int = 5,
    cost_bps: float = DEFAULT_COST_BPS,
    sectors: dict[str, str] | None = None,
    interval_half_width: float | None = None,
) -> dict[str, Any]:
    frame = _frame(pred, actual, dates, symbols)
    if frame.empty:
        return {
            "horizon": horizon,
            "cost_bps": cost_bps,
            "pooled": pooled_metrics(pred, actual),
            "cross_sectional": cross_sectional(frame),
            "long_short": long_short(frame, cost_bps=cost_bps),
            "bootstrap": {},
            "per_symbol": {},
            "per_sector": {},
            "baselines": baselines(frame),
            "calibration": [],
            "interval": {},
        }
    ics = daily_ic(frame)
    report = {
        "horizon": horizon,
        "cost_bps": cost_bps,
        "pooled": pooled_metrics(frame["pred"].to_numpy(), frame["actual"].to_numpy()),
        "cross_sectional": cross_sectional(frame),
        "long_short": long_short(frame, cost_bps=cost_bps),
        "bootstrap": {
            "mean_ic": bootstrap_ci(ics.to_numpy()) if not ics.empty else {},
            "long_short": bootstrap_ci(
                _long_short_series(frame, cost_bps=cost_bps)[0]
            ),
        },
        "per_symbol": per_symbol(frame),
        "per_sector": per_sector(frame, sectors),
        "baselines": baselines(frame),
        "calibration": calibration_table(frame),
        "interval": (
            interval_coverage(
                frame["pred"].to_numpy(),
                frame["actual"].to_numpy(),
                interval_half_width,
            )
            if interval_half_width
            else {}
        ),
    }
    return report
