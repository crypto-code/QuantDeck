from datetime import datetime

import pandas as pd

from app.ml.dataset import MIN_NEWS_COVERAGE, _gate_feature_columns
from app.services.market_clock import news_available_at


def test_news_after_close_moves_to_next_session():
    assert news_available_at(datetime(2026, 11, 13, 21, 5)) == datetime(2026, 11, 16, 14, 30)


def test_news_before_close_stays_same_session():
    assert news_available_at(datetime(2026, 11, 13, 14, 0)) == datetime(2026, 11, 13, 14, 0)


def test_weekend_news_moves_to_monday():
    assert news_available_at(datetime(2026, 11, 15, 15, 0)) == datetime(2026, 11, 16, 14, 30)


def test_gate_drops_constant_news_features():
    rows = 100
    frame = pd.DataFrame(
        {
            "ret_1": range(rows),
            "news_pulse": [0.0] * rows,
            "ev_earnings": [1.0 if index % 2 == 0 else 0.0 for index in range(rows)],
            "ev_ma": [0.0] * rows,
        }
    )
    included, coverage, excluded = _gate_feature_columns(
        [("AAPL", frame, pd.DataFrame())],
        ["ret_1", "news_pulse", "ev_earnings", "ev_ma"],
    )
    assert included == ["ret_1", "ev_earnings"]
    assert "news_pulse" in excluded and "ev_ma" in excluded
    assert coverage["news_pulse"]["nonzero_fraction"] == 0.0
    assert coverage["ev_earnings"]["nonzero_fraction"] == 0.5
    assert MIN_NEWS_COVERAGE == 0.02
