from __future__ import annotations

import io
import zipfile
from datetime import date, datetime

from app.services.gdelt import (
    GDELT_START,
    GDELT_ALIASES,
    parse_export_day,
)


def _row(
    actor1: str,
    type1: str,
    actor2: str = "",
    type2: str = "",
    *,
    tone: float = 0.0,
    url: str = "",
    event: str = "010",
    articles: int = 2,
) -> list[str]:
    row = [""] * 58
    row[0] = "1"
    row[1] = "20240105"
    row[5] = "MNCUSA" if type1 == "MNC" else ""
    row[6] = actor1
    row[12] = type1
    row[15] = "MNCUSA" if type2 == "MNC" else ""
    row[16] = actor2
    row[22] = type2
    row[26] = event
    row[33] = str(articles)
    row[34] = str(tone)
    row[57] = url
    return row


def _zip(rows: list[list[str]], name: str = "20240105.export.CSV") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        text = "\n".join("\t".join(row) for row in rows)
        archive.writestr(name, text)
    return buffer.getvalue()


def test_alias_map_covers_watchlist() -> None:
    for symbol in ("AAPL", "AMD", "GOOG", "MSFT", "NVDA", "TSLA"):
        assert symbol in GDELT_ALIASES
    assert "SPY" not in GDELT_ALIASES
    assert GDELT_START == date(2017, 1, 1)


def test_parse_export_day_aggregates_symbols_and_tone() -> None:
    content = _zip(
        [
            _row("MNCUSA APPLE INC MNC", "MNC", "UNITED STATES JUD USAJUD", "JUD", tone=-10, url="https://example.com/apple-outlook.html"),
            _row("MNCUSA MICROSOFT MNC", "MNC", tone=10, url="https://example.com/apple-outlook.html"),
            _row("JUD FEDERAL JUDGE JUD", "JUD", "MNCUSA APPLE INC MNC", "MNC", tone=0, url="https://example.com/apple-outlook.html"),
            _row("MNCUSA PINEAPPLE MNC", "MNC", tone=50, url="https://example.com/pineapple.html"),
            _row("MNCUSA ADVANCED MICRO DEVICES MNC", "MNC", tone=-20, url="https://example.com/amd-results.html"),
            _row("MNCUSA TESLA MOTORS MNC", "MNC", tone=20, url="https://example.com/tesla-results.html"),
        ]
    )
    items = parse_export_day(content, date(2024, 1, 5), ["AAPL", "MSFT", "AMD", "TSLA", "SPY"])
    by_url = {item["url"]: item for item in items}
    assert set(by_url) == {
        "https://example.com/apple-outlook.html",
        "https://example.com/amd-results.html",
        "https://example.com/tesla-results.html",
    }
    apple = by_url["https://example.com/apple-outlook.html"]
    assert apple["symbols"] == ["AAPL", "MSFT"]
    assert abs(apple["sentiment"] - 0.0) < 1e-9
    assert apple["sentiment_label"] == "neutral"
    assert apple["source"] == "example.com"
    assert "apple outlook" in apple["headline"].lower()
    assert apple["published_at"] == datetime(2024, 1, 5, 21, 0)
    assert apple["available_at"] == datetime(2024, 1, 8, 14, 30)
    assert by_url["https://example.com/amd-results.html"]["symbols"] == ["AMD"]
    assert by_url["https://example.com/tesla-results.html"]["symbols"] == ["TSLA"]


def test_parse_export_day_ids_are_stable() -> None:
    content = _zip([_row("MNCUSA NVIDIA CORP MNC", "MNC", url="https://example.com/nvda.html")])
    first = parse_export_day(content, date(2024, 1, 5), ["NVDA"])
    second = parse_export_day(content, date(2024, 1, 5), ["NVDA"])
    assert first[0]["id"] == second[0]["id"]


def test_parse_export_day_caps_items_per_symbol() -> None:
    rows = [
        _row("MNCUSA NVIDIA CORP MNC", "MNC", url=f"https://example.com/nvda-{index}.html")
        for index in range(30)
    ]
    items = parse_export_day(_zip(rows), date(2024, 1, 5), ["NVDA"])
    assert len(items) == 20


def test_parse_export_day_ignores_non_business_actors() -> None:
    content = _zip([_row("APPLE FAN CLUB", "CVL", url="https://example.com/fan.html")])
    assert parse_export_day(content, date(2024, 1, 5), ["AAPL"]) == []
