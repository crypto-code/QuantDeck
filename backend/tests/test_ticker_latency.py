from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pandas as pd
import pytest

from app.models import FundamentalSnapshot, Insight
from app.routers.tickers import bars_endpoint, technicals_endpoint
from app.services import bars as bars_service
from app.services import fundamentals, insights, predictions
from app.services import fundamental_schema as schema
from app.services.cache import cache
from app.utils import utcnow


def _frame(periods: int = 80) -> pd.DataFrame:
    index = pd.bdate_range(end=date.today(), periods=periods)
    close = pd.Series(range(100, 100 + periods), index=index, dtype=float)
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 1e6,
        },
        index=index,
    )


@pytest.mark.asyncio
async def test_prediction_single_flight(monkeypatch: pytest.MonkeyPatch, session_factory) -> None:
    calls = 0

    async def fake_remote(symbol: str, horizon: int, force: bool):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {
            "symbol": symbol,
            "horizon": horizon,
            "expected_return": 0.0123,
            "model_version": "fake",
        }

    monkeypatch.setattr(predictions, "_remote_prediction", fake_remote)
    monkeypatch.setattr(predictions.settings, "predict_on_demand", True)

    async with session_factory() as first_session, session_factory() as second_session:
        first, second = await asyncio.gather(
            predictions.get_prediction(first_session, "AAPL", 5),
            predictions.get_prediction(second_session, "AAPL", 5),
        )

    assert calls == 1
    assert first["expected_return"] == second["expected_return"] == pytest.approx(0.0123)
    assert {first["cached"], second["cached"]} == {False, True}


@pytest.mark.asyncio
async def test_get_predictions_only_requested_horizons(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    seen: list[int] = []

    async def fake_get_prediction(session, symbol, horizon=5, force=False, allow_remote=True, featured=None):
        seen.append(int(horizon))
        return {"symbol": symbol, "horizon": horizon}

    monkeypatch.setattr(predictions, "get_prediction", fake_get_prediction)

    async with session_factory() as session:
        out = await predictions.get_predictions(session, "MSFT", [1, 10])

    assert sorted(out) == [1, 10]
    assert seen == [1, 10]


@pytest.mark.asyncio
async def test_worker_client_is_reused_and_closes() -> None:
    first = await predictions._worker_client()
    second = await predictions._worker_client()
    assert second is first
    await predictions.close()
    assert first.is_closed


@pytest.mark.asyncio
async def test_fresh_insight_returns_cached_without_refresh(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    scheduled: list[str] = []
    monkeypatch.setattr(insights, "_schedule_refresh", scheduled.append)

    async with session_factory() as session:
        session.add(
            Insight(
                symbol="AAPL",
                as_of=utcnow(),
                payload_json={"symbol": "AAPL", "available": True, "stance": "neutral"},
            )
        )
        await session.commit()
        payload = await insights.get_insights(session, "AAPL")

    assert payload["stance"] == "neutral"
    assert scheduled == []


@pytest.mark.asyncio
async def test_stale_insight_returns_immediately_and_schedules_refresh(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    scheduled: list[str] = []
    monkeypatch.setattr(insights, "_schedule_refresh", scheduled.append)

    async with session_factory() as session:
        session.add(
            Insight(
                symbol="AAPL",
                as_of=utcnow() - timedelta(hours=7),
                payload_json={"symbol": "AAPL", "available": True, "stance": "bearish"},
            )
        )
        await session.commit()
        payload = await insights.get_insights(session, "AAPL")

    assert payload["stance"] == "bearish"
    assert scheduled == ["AAPL"]


@pytest.mark.asyncio
async def test_missing_insight_builds_baseline_without_prediction(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    calls: list[tuple[str, bool]] = []
    scheduled: list[str] = []

    async def fake_build(session, symbol, allow_prediction=True):
        calls.append((symbol, allow_prediction))
        return {"symbol": symbol, "available": True, "stance": "neutral"}

    monkeypatch.setattr(insights, "build_insights", fake_build)
    monkeypatch.setattr(insights, "_schedule_refresh", scheduled.append)

    async with session_factory() as session:
        payload = await insights.get_insights(session, "MSFT")

    assert payload["available"] is True
    assert calls == [("MSFT", False)]
    assert scheduled == ["MSFT"]


@pytest.mark.asyncio
async def test_insights_background_refresh_dedupes(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    insights._refresh_tasks.clear()
    calls: list[tuple[str, bool]] = []

    async def fake_build(session, symbol, allow_prediction=True):
        calls.append((symbol, allow_prediction))
        await asyncio.sleep(0.01)
        return {"symbol": symbol, "available": True}

    monkeypatch.setattr(insights, "build_insights", fake_build)
    monkeypatch.setattr(insights, "SessionLocal", session_factory)

    insights._schedule_refresh("AAPL")
    task = insights._refresh_tasks["AAPL"]
    insights._schedule_refresh("AAPL")
    assert insights._refresh_tasks["AAPL"] is task

    await task
    await asyncio.sleep(0)

    assert calls == [("AAPL", True)]
    assert "AAPL" not in insights._refresh_tasks


@pytest.mark.asyncio
async def test_bars_endpoint_serves_stored_rows_without_fetch(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    async def fake_read(session, symbol, timeframe="1d", limit=1500):
        return [{"date": "2026-01-02", "close": 101.0}]

    async def fail_ensure(*args, **kwargs):
        raise AssertionError("ensure should not run on a warm read")

    scheduled: list[tuple[str, str]] = []
    monkeypatch.setattr(bars_service, "read_bars", fake_read)
    monkeypatch.setattr(bars_service, "ensure_daily_bars", fail_ensure)
    monkeypatch.setattr(bars_service, "ensure_intraday_bars", fail_ensure)
    monkeypatch.setattr(
        bars_service,
        "schedule_refresh",
        lambda symbol, timeframe="1d", **kwargs: scheduled.append((symbol, timeframe)),
    )

    async with session_factory() as session:
        payload = await bars_endpoint(
            "AAPL", timeframe="1d", limit=120, refresh=False, session=session
        )

    assert payload["count"] == 1
    assert payload["bars"][0]["close"] == 101.0
    assert scheduled == [("AAPL", "1d")]


@pytest.mark.asyncio
async def test_bars_endpoint_fetches_on_cold_start(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    reads = 0

    async def fake_read(session, symbol, timeframe="1d", limit=1500):
        nonlocal reads
        reads += 1
        return [] if reads == 1 else [{"date": "2026-01-02", "close": 99.0}]

    ensured: list[tuple[str, int, bool]] = []

    async def fake_ensure(session, symbol, years=20, force=False):
        ensured.append((symbol, years, force))
        return 1

    scheduled: list[tuple] = []
    monkeypatch.setattr(bars_service, "read_bars", fake_read)
    monkeypatch.setattr(bars_service, "ensure_daily_bars", fake_ensure)
    monkeypatch.setattr(bars_service, "schedule_refresh", lambda *a, **k: scheduled.append(a))

    async with session_factory() as session:
        payload = await bars_endpoint(
            "MSFT", timeframe="1d", limit=120, refresh=False, session=session
        )

    assert ensured == [("MSFT", 20, False)]
    assert payload["count"] == 1
    assert scheduled == []


@pytest.mark.asyncio
async def test_bars_endpoint_explicit_refresh_forces_sync(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    async def fake_read(session, symbol, timeframe="1d", limit=1500):
        return [{"date": "2026-01-02", "close": 100.0}]

    ensured: list[bool] = []

    async def fake_ensure(session, symbol, years=20, force=False):
        ensured.append(force)
        return 1

    scheduled: list[tuple] = []
    monkeypatch.setattr(bars_service, "read_bars", fake_read)
    monkeypatch.setattr(bars_service, "ensure_daily_bars", fake_ensure)
    monkeypatch.setattr(bars_service, "schedule_refresh", lambda *a, **k: scheduled.append(a))

    async with session_factory() as session:
        payload = await bars_endpoint(
            "NVDA", timeframe="1d", limit=50, refresh=True, session=session
        )

    assert ensured == [True]
    assert payload["count"] == 1
    assert scheduled == []


@pytest.mark.asyncio
async def test_bars_background_refresh_dedupes(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    cache.clear()
    bars_service._refresh_tasks.clear()
    calls: list[tuple[str, int, bool]] = []

    async def fake_ensure(session, symbol, years=20, force=False):
        calls.append((symbol, years, force))
        await asyncio.sleep(0.01)
        return 1

    monkeypatch.setattr(bars_service, "ensure_daily_bars", fake_ensure)
    monkeypatch.setattr(bars_service, "SessionLocal", session_factory)

    bars_service.schedule_refresh("AAPL", "1d")
    task = bars_service._refresh_tasks[("AAPL", "1d", False)]
    bars_service.schedule_refresh("AAPL", "1d")
    assert bars_service._refresh_tasks[("AAPL", "1d", False)] is task

    await task
    await asyncio.sleep(0)

    assert calls == [("AAPL", 20, False)]
    assert ("AAPL", "1d", False) not in bars_service._refresh_tasks


@pytest.mark.asyncio
async def test_technicals_endpoint_loads_only_the_symbol(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    loaded: list[str] = []

    async def fake_load(session, symbol, years=20):
        loaded.append(symbol)
        return _frame()

    monkeypatch.setattr(bars_service, "load_daily_frame", fake_load)

    async with session_factory() as session:
        payload = await technicals_endpoint("AAPL", session=session)

    assert loaded == ["AAPL"]
    assert payload["symbol"] == "AAPL"
    assert payload["technicals"]


@pytest.mark.asyncio
async def test_stale_fundamentals_returns_immediately(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    scheduled: list[str] = []
    fetch_calls = 0

    async def fail_fetch(*args, **kwargs):
        nonlocal fetch_calls
        fetch_calls += 1
        raise AssertionError("provider fetch should not run in the request path")

    monkeypatch.setattr(fundamentals, "_fetch_live", fail_fetch)
    monkeypatch.setattr(fundamentals, "_schedule_refresh", scheduled.append)

    async with session_factory() as session:
        session.add(
            FundamentalSnapshot(
                symbol="AAPL",
                as_of=utcnow() - timedelta(hours=48),
                source="yfinance",
                payload_json={"name": "Apple", "market_cap": 500, "price": 50},
                earnings_json=[],
                stale_after=utcnow() - timedelta(hours=12),
                updated_at=utcnow() - timedelta(hours=48),
                error="",
            )
        )
        await session.commit()
        payload = await fundamentals.get_fundamentals(session, "AAPL")

    assert fetch_calls == 0
    assert scheduled == ["AAPL"]
    assert payload["stale"] is True
    assert payload["market_cap"] == 500
    assert payload["source"] == "yfinance"


@pytest.mark.asyncio
async def test_missing_fundamentals_returns_loading_without_blocking(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    scheduled: list[str] = []
    fetch_calls = 0

    async def fail_fetch(*args, **kwargs):
        nonlocal fetch_calls
        fetch_calls += 1
        raise AssertionError("provider fetch should not run in the request path")

    monkeypatch.setattr(fundamentals, "_fetch_live", fail_fetch)
    monkeypatch.setattr(fundamentals, "_schedule_refresh", scheduled.append)

    async with session_factory() as session:
        payload = await fundamentals.get_fundamentals(session, "ZZZZ")

    assert fetch_calls == 0
    assert scheduled == ["ZZZZ"]
    assert payload["stale"] is True
    assert payload["error"] == "loading"


@pytest.mark.asyncio
async def test_fresh_fundamentals_does_not_schedule_refresh(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    scheduled: list[str] = []
    monkeypatch.setattr(fundamentals, "_schedule_refresh", scheduled.append)

    async with session_factory() as session:
        session.add(
            FundamentalSnapshot(
                symbol="AAPL",
                as_of=utcnow(),
                source="yfinance",
                payload_json={"name": "Apple", "market_cap": 500},
                earnings_json=[],
                stale_after=utcnow() + timedelta(hours=36),
                updated_at=utcnow(),
                error="",
            )
        )
        await session.commit()
        payload = await fundamentals.get_fundamentals(session, "AAPL")

    assert scheduled == []
    assert payload["stale"] is False


@pytest.mark.asyncio
async def test_fundamentals_background_refresh_persists(
    monkeypatch: pytest.MonkeyPatch, session_factory
) -> None:
    fundamentals._refresh_tasks.clear()
    calls: list[tuple[str, bool]] = []

    async def fake_live(session, symbol, refresh):
        calls.append((symbol, refresh))
        return (
            schema.derive_metrics({"name": "Fresh Corp", "market_cap": 700, "price": 70}),
            [],
            ["yfinance"],
            [],
            None,
        )

    monkeypatch.setattr(fundamentals, "_fetch_live", fake_live)
    monkeypatch.setattr(fundamentals, "SessionLocal", session_factory)

    fundamentals._schedule_refresh("AAPL")
    task = fundamentals._refresh_tasks["AAPL"]
    fundamentals._schedule_refresh("AAPL")
    assert fundamentals._refresh_tasks["AAPL"] is task

    await task
    await asyncio.sleep(0)

    assert calls == [("AAPL", True)]
    assert "AAPL" not in fundamentals._refresh_tasks

    async with session_factory() as session:
        row = await session.get(FundamentalSnapshot, "AAPL")
        assert row is not None
        assert row.payload_json["market_cap"] == 700
        assert row.updated_at is not None
