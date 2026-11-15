from __future__ import annotations

import pandas as pd

from app.ml.features import EVENT_FLAGS, compute_features
from app.services.sec_edgar import _event_for_items, _item_codes, _item_label


def test_item_codes_parsing() -> None:
    assert _item_codes("2.02, 9.01") == {"2.02", "9.01"}
    assert _item_codes(None) == set()


def test_event_mapping() -> None:
    assert _event_for_items({"2.02"}) == "earnings"
    assert _event_for_items({"1.01", "9.01"}) == "ma"
    assert _event_for_items({"3.01"}) == "legal"
    assert _event_for_items({"5.02"}) == "general"


def test_item_label() -> None:
    assert _item_label({"2.02"}) == "Results of Operations and Financial Condition"
    assert _item_label({"1.01"}) == "Entry into a Material Definitive Agreement"
    assert _item_label(set()) == ""


def test_event_flags_from_dict_and_json() -> None:
    dates = pd.date_range("2024-01-01", periods=40, freq="B")
    index = [value.date() for value in dates]
    flags = [{"earnings": 1}, {"earnings": 0, "ma": 1}, '{"legal": 1}', {}, None]
    price = pd.DataFrame(
        {
            "open": 1.0,
            "high": 1.0,
            "low": 1.0,
            "close": 1.0,
            "volume": 100.0,
        },
        index=index,
    )
    signal = pd.DataFrame(
        {
            "sentiment_ema_3": 0.0,
            "sentiment_ema_7": 0.0,
            "sentiment_dispersion": 0.0,
            "news_volume_z": 0.0,
            "novelty": 0.0,
            "news_pulse": 0.0,
            "event_flags_json": [flags[i % len(flags)] for i in range(40)],
        },
        index=index,
    )
    features = compute_features(price, signal_df=signal)
    for flag in EVENT_FLAGS:
        assert f"ev_{flag}" in features.columns
    assert features["ev_earnings"].sum() == 8
    assert features["ev_ma"].sum() == 8
    assert features["ev_legal"].sum() == 8
