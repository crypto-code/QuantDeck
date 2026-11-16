import numpy as np

from app.ml.train import MIN_ENSEMBLE_VAL_ROWS, _select_ensemble


def test_low_validation_rows_uses_equal_weights():
    y = np.linspace(-1, 1, 20)
    preds = {"ridge": y + 0.01, "lightgbm": y - 0.01}
    result = _select_ensemble(preds, preds, y, y)
    assert result["selection"] == "equal"
    assert result["guard"].startswith("low_val_rows")
    assert set(result["weights"]) == {"ridge", "lightgbm"}


def test_negative_validation_ic_falls_back_to_equal():
    rng = np.random.default_rng(7)
    y = rng.normal(size=MIN_ENSEMBLE_VAL_ROWS * 2)
    preds = {"ridge": -y + rng.normal(scale=0.2, size=len(y)), "lightgbm": -y + rng.normal(scale=0.2, size=len(y))}
    result = _select_ensemble(preds, preds, y, y)
    assert result["selection"] == "equal"
    assert result["guard"].startswith("equal_default")


def test_ensemble_never_keeps_zero_weight_members():
    rng = np.random.default_rng(11)
    y = rng.normal(size=MIN_ENSEMBLE_VAL_ROWS * 2)
    preds = {
        "ridge": y + rng.normal(scale=0.1, size=len(y)),
        "lightgbm": rng.normal(size=len(y)),
        "histgb": rng.normal(size=len(y)),
    }
    result = _select_ensemble(preds, preds, y, y)
    assert all(value > 0 for value in result["weights"].values())
