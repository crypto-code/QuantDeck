from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from app.ml.evaluation import (
    bootstrap_ci,
    cross_sectional,
    evaluation_report,
    long_short,
    per_symbol,
)


def _panel(days: int = 40, symbols: int = 12) -> tuple[np.ndarray, np.ndarray, list[date], list[str]]:
    rng = np.random.default_rng(7)
    dates: list[date] = []
    names: list[str] = []
    pred: list[float] = []
    actual: list[float] = []
    start = date(2024, 1, 2)
    universe = [f"S{i:02d}" for i in range(symbols)]
    for step in range(days):
        signal = rng.normal(size=symbols)
        noise = rng.normal(scale=0.2, size=symbols)
        for index, symbol in enumerate(universe):
            dates.append(start + timedelta(days=step))
            names.append(symbol)
            pred.append(float(signal[index]))
            actual.append(float(signal[index] + noise[index]))
    return np.asarray(pred), np.asarray(actual), dates, names


def test_cross_sectional_detects_signal() -> None:
    pred, actual, dates, names = _panel()
    report = evaluation_report(pred, actual, dates, names, horizon=5)
    assert report["cross_sectional"]["mean_ic"] > 0.8
    assert report["cross_sectional"]["days"] >= 30
    assert report["pooled"]["ic"] > 0.5


def test_long_short_positive_with_costs() -> None:
    pred, actual, dates, names = _panel()
    frame = pd.DataFrame(
        {"pred": pred, "actual": actual, "date": dates, "symbol": names}
    )
    result = long_short(frame, cost_bps=5.0)
    assert result["mean_daily"] > 0.0
    assert result["sharpe"] > 0.0
    assert result["days"] >= 30


def test_per_symbol_and_bootstrap() -> None:
    pred, actual, dates, names = _panel()
    frame = pd.DataFrame(
        {"pred": pred, "actual": actual, "date": dates, "symbol": names}
    )
    metrics = per_symbol(frame, min_obs=10)
    assert set(metrics) == set(names)
    interval = bootstrap_ci(np.asarray([0.1, 0.2, 0.3, 0.4, 0.5]))
    assert interval["low"] <= interval["mean"] <= interval["high"]


def test_evaluation_report_shape() -> None:
    pred, actual, dates, names = _panel()
    sectors = {name: ("Tech" if index % 2 == 0 else "Financials") for index, name in enumerate(sorted(set(names)))}
    report = evaluation_report(
        pred,
        actual,
        dates,
        names,
        horizon=10,
        sectors=sectors,
        interval_half_width=0.5,
    )
    assert set(report) >= {
        "pooled",
        "cross_sectional",
        "long_short",
        "bootstrap",
        "per_symbol",
        "per_sector",
        "baselines",
        "calibration",
        "interval",
    }
    assert report["baselines"]["equal_weight"]["days"] >= 30
    assert report["horizon"] == 10
    assert set(report["per_sector"]) == {"Tech", "Financials"}
    assert 0.0 <= report["interval"]["coverage"] <= 1.0
    assert len(report["calibration"]) >= 2
