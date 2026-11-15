from datetime import date, timedelta

import numpy as np

from app.ml.evaluation import conformal_calibration
from app.ml.dataset import (
    Panel,
    SequenceDataset,
    SplitBounds,
    TabularSet,
    _cross_sectional_targets,
    _global_split_definition,
    _index_pairs,
    _winsorize_targets,
)


def _weekdays(count: int) -> list[date]:
    start = date(2020, 1, 1)
    return [start + timedelta(days=offset) for offset in range(count * 2) if (start + timedelta(days=offset)).weekday() < 5][:count]


def test_global_split_has_purge_gaps():
    days = _weekdays(400)
    split = _global_split_definition([days], horizon=5)
    fold = split["folds"][0]
    assert fold["purge_days"] == 5
    assert fold["embargo_days"] == 5
    assert fold["train_end"] < fold["val_start"] < fold["val_end"] < fold["test_start"]
    assert (date.fromisoformat(fold["val_start"]) - date.fromisoformat(fold["train_end"])).days >= 5


def test_index_pairs_respects_global_boundaries():
    total = 120
    horizon = 5
    bounds = SplitBounds(train_end=70, val_start=70, val_end=90, test_start=95, total=total)
    panel = Panel(
        symbols=["AAPL"],
        arrays=[np.zeros((total, 2), dtype=np.float32)],
        targets=[np.arange(total, dtype=np.float32)],
        dates=[_weekdays(total)],
        closes=[np.ones(total, dtype=np.float32)],
        feature_cols=["a", "b"],
        splits=[bounds],
        window=10,
        horizon=horizon,
        mean=np.zeros(2, dtype=np.float32),
        std=np.ones(2, dtype=np.float32),
    )
    train = [t for _, t in _index_pairs(panel, "train")]
    val = [t for _, t in _index_pairs(panel, "val")]
    test = [t for _, t in _index_pairs(panel, "test")]
    assert max(train) + horizon < bounds.val_start
    assert min(val) >= bounds.val_start
    assert max(val) + horizon < bounds.val_end
    assert min(test) >= bounds.test_start
    assert max(test) + horizon < bounds.total


def test_cross_sectional_targets_are_centered():
    days = _weekdays(3)
    dates = [days, days, days]
    targets = [
        np.array([1.0, 2.0, np.nan], dtype=np.float32),
        np.array([3.0, 4.0, np.nan], dtype=np.float32),
        np.array([5.0, 6.0, np.nan], dtype=np.float32),
    ]
    ranks, excess = _cross_sectional_targets(targets, dates)
    for row in range(2):
        values = np.array([ranks[i][row] for i in range(3)])
        assert np.allclose(values.mean(), 0.0, atol=1e-6)
        assert values.min() >= -0.5 and values.max() <= 0.5
        excess_values = np.array([excess[i][row] for i in range(3)])
        assert np.allclose(excess_values.sum(), 0.0, atol=1e-5)
    assert np.isnan(ranks[0][2])


def test_winsorize_targets_uses_training_window():
    values = np.linspace(-5.0, 5.0, 25, dtype=np.float32)
    targets = [values]
    bounds = SplitBounds(train_end=23, val_start=23, val_end=24, test_start=24, total=25)
    clipped, lower, upper = _winsorize_targets(targets, [bounds])
    assert lower >= -5.0 and upper <= 5.0
    assert abs(float(clipped[0][0]) - lower) < 1e-5
    assert abs(float(clipped[0][-1]) - upper) < 1e-5


def test_tabular_set_selects_rank_target():
    total = 120
    bounds = SplitBounds(train_end=70, val_start=70, val_end=90, test_start=95, total=total)
    panel = Panel(
        symbols=["AAPL"],
        arrays=[np.zeros((total, 2), dtype=np.float32)],
        targets=[np.arange(total, dtype=np.float32)],
        dates=[_weekdays(total)],
        closes=[np.ones(total, dtype=np.float32)],
        feature_cols=["a", "b"],
        splits=[bounds],
        window=10,
        horizon=5,
        mean=np.zeros(2, dtype=np.float32),
        std=np.ones(2, dtype=np.float32),
        rank_targets=[np.full(total, 0.25, dtype=np.float32)],
        excess_targets=[np.full(total, -0.1, dtype=np.float32)],
    )
    rank = TabularSet(panel, "val", target="rank")
    excess = TabularSet(panel, "val", target="excess")
    assert np.allclose(rank.y, 0.25)
    assert np.allclose(excess.y, -0.1)


def test_tabular_set_uses_recency_weights_on_train():
    total = 120
    bounds = SplitBounds(train_end=70, val_start=70, val_end=90, test_start=95, total=total)
    panel = Panel(
        symbols=["AAPL"],
        arrays=[np.zeros((total, 2), dtype=np.float32)],
        targets=[np.zeros(total, dtype=np.float32)],
        dates=[_weekdays(total)],
        closes=[np.ones(total, dtype=np.float32)],
        feature_cols=["a", "b"],
        splits=[bounds],
        window=10,
        horizon=5,
        mean=np.zeros(2, dtype=np.float32),
        std=np.ones(2, dtype=np.float32),
    )
    train = TabularSet(panel, "train")
    val = TabularSet(panel, "val")
    assert len(train.sample_weights) == len(train)
    assert float(train.sample_weights.mean()) == np.float32(1.0)
    assert float(train.sample_weights[-1]) > float(train.sample_weights[0])
    assert np.allclose(val.sample_weights, 1.0)


def test_sequence_dataset_target_mode():
    total = 120
    bounds = SplitBounds(train_end=70, val_start=70, val_end=90, test_start=95, total=total)
    panel = Panel(
        symbols=["AAPL"],
        arrays=[np.zeros((total, 2), dtype=np.float32)],
        targets=[np.zeros(total, dtype=np.float32)],
        dates=[_weekdays(total)],
        closes=[np.ones(total, dtype=np.float32)],
        feature_cols=["a", "b"],
        splits=[bounds],
        window=10,
        horizon=5,
        mean=np.zeros(2, dtype=np.float32),
        std=np.ones(2, dtype=np.float32),
        rank_targets=[np.full(total, 0.25, dtype=np.float32)],
        excess_targets=[np.full(total, -0.1, dtype=np.float32)],
    )
    _x, y, weight = SequenceDataset(panel, "train", target="rank")[0]
    assert float(y) == 25.0
    assert float(weight) > 0
    _x, y, _weight = SequenceDataset(panel, "train", target="excess")[0]
    assert float(y) == -10.0


def test_conformal_calibration_reports_test_coverage():
    val_pred = np.zeros(100)
    val_actual = np.linspace(-0.05, 0.05, 100)
    test_pred = np.zeros(20)
    test_actual = np.linspace(-0.01, 0.01, 20)
    result = conformal_calibration(val_pred, val_actual, test_pred, test_actual, coverage=0.8)
    assert result["half_width"] > 0
    assert 0.0 <= result["test"]["coverage"] <= 1.0
    assert result["test"]["n"] == 20
