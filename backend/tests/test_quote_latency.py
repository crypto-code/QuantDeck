from __future__ import annotations

import asyncio
import time

import pytest
from sqlalchemy import select

from app.models import QuoteCache


@pytest.fixture(autouse=True)
def isolated_quote_state(monkeypatch):
    from app.services import cache as cache_mod
    from app.services import finnhub, market_clock, quotes
    from app.services.quote_hub import hub

    cache_mod.cache.clear()
    hub.quotes.clear()
    hub.clients.clear()
    hub.refcounts.clear()
    hub.stream_symbols.clear()
    hub._seed_tasks.clear()
    monkeypatch.setattr(quotes, "_refresh_lock", asyncio.Lock())
    monkeypatch.setattr(market_clock, "_state_lock", asyncio.Lock())
    monkeypatch.setattr(finnhub, "_rate_lock", asyncio.Lock())
    monkeypatch.setattr(finnhub, "_rate_semaphore", asyncio.Semaphore(finnhub._MAX_CONCURRENCY))
    monkeypatch.setattr(finnhub, "_last_call", 0.0)
    yield


def _snapshot(price: float, prev_close: float) -> dict:
    return {
        "latestTrade": {"p": price},
        "dailyBar": {"o": prev_close, "h": price, "l": prev_close, "v": 1000, "c": price},
        "prevDailyBar": {"c": prev_close},
    }


async def test_get_quotes_batches_snapshot_and_persists(session_factory, monkeypatch):
    from app.services import alpaca, finnhub, market_clock, quotes
    from app.services.quote_hub import hub

    async def fake_state(force: bool = False):
        return {"is_open": True, "status": "open", "session": "regular"}

    snapshot_calls = 0
    requested: list[list[str]] = []

    async def fake_snapshot(symbols: list[str]):
        nonlocal snapshot_calls
        snapshot_calls += 1
        requested.append(list(symbols))
        return {"AAPL": _snapshot(101.0, 100.0), "MSFT": _snapshot(201.0, 200.0)}

    finnhub_calls = 0

    async def fake_finnhub(symbol: str):
        nonlocal finnhub_calls
        finnhub_calls += 1
        return None

    monkeypatch.setattr(market_clock, "get_market_state", fake_state)
    monkeypatch.setattr(alpaca, "get_snapshot", fake_snapshot)
    monkeypatch.setattr(finnhub, "quote", fake_finnhub)

    async with session_factory() as session:
        result = await quotes.get_quotes(session, ["aapl", "AAPL", "msft", ""])

    assert set(result) == {"AAPL", "MSFT"}
    assert result["AAPL"]["price"] == 101.0
    assert result["AAPL"]["prev_close"] == 100.0
    assert result["MSFT"]["change_pct"] == pytest.approx(0.5)
    assert snapshot_calls == 1
    assert requested == [["AAPL", "MSFT"]]
    assert finnhub_calls == 0
    assert hub.quotes["AAPL"]["price"] == 101.0

    async with session_factory() as session:
        rows = (await session.execute(select(QuoteCache))).scalars().all()
    assert {row.symbol for row in rows} == {"AAPL", "MSFT"}
    assert next(row for row in rows if row.symbol == "MSFT").price == 201.0


async def test_get_quotes_coalesces_concurrent_refresh(session_factory, monkeypatch):
    from app.services import alpaca, finnhub, market_clock, quotes

    async def fake_state(force: bool = False):
        return {"is_open": True, "status": "open", "session": "regular"}

    snapshot_calls = 0
    started = asyncio.Event()
    release = asyncio.Event()

    async def fake_snapshot(symbols: list[str]):
        nonlocal snapshot_calls
        snapshot_calls += 1
        started.set()
        await release.wait()
        return {symbol: _snapshot(150.0, 149.0) for symbol in symbols}

    async def fake_finnhub(symbol: str):
        raise AssertionError("finnhub should not be reached")

    monkeypatch.setattr(market_clock, "get_market_state", fake_state)
    monkeypatch.setattr(alpaca, "get_snapshot", fake_snapshot)
    monkeypatch.setattr(finnhub, "quote", fake_finnhub)

    async def fetch():
        async with session_factory() as session:
            return await quotes.get_quotes(session, ["AAPL", "MSFT"])

    tasks = [asyncio.create_task(fetch()) for _ in range(6)]
    await started.wait()
    await asyncio.sleep(0.05)
    release.set()
    results = await asyncio.gather(*tasks)

    assert snapshot_calls == 1
    assert all(set(result) == {"AAPL", "MSFT"} for result in results)
    assert all(result["AAPL"]["price"] == 150.0 for result in results)


async def test_market_clock_single_flight(monkeypatch):
    from app.services import alpaca, market_clock
    from app.services.cache import cache

    cache.clear()
    clock_calls = 0
    started = asyncio.Event()
    release = asyncio.Event()

    async def fake_local() -> dict:
        return {
            "status": "closed",
            "session": "closed",
            "is_open": False,
            "label": "Market Closed",
            "server_time": "2026-01-01T00:00:00Z",
            "et_time": "2025-12-31T19:00:00-05:00",
            "et_clock": "7:00:00 PM ET",
            "et_date": "2025-12-31",
            "next_open": None,
            "next_close": None,
            "seconds_to_open": None,
            "seconds_to_close": None,
            "holiday": None,
            "source": "calendar",
        }

    async def fake_clock():
        nonlocal clock_calls
        clock_calls += 1
        started.set()
        await release.wait()
        return {
            "is_open": True,
            "next_open": "2026-01-02T14:30:00Z",
            "next_close": "2026-01-02T21:00:00Z",
        }

    monkeypatch.setattr(market_clock, "asyncio_safe_local_state", fake_local)
    monkeypatch.setattr(alpaca, "get_clock", fake_clock)

    tasks = [asyncio.create_task(market_clock.get_market_state()) for _ in range(5)]
    await started.wait()
    await asyncio.sleep(0.05)
    release.set()
    states = await asyncio.gather(*tasks)

    assert clock_calls == 1
    assert all(state["source"] == "alpaca" and state["is_open"] for state in states)


async def test_finnhub_limiter_allows_bounded_overlap(monkeypatch):
    from app.services import finnhub

    monkeypatch.setattr(finnhub, "configured", lambda: True)

    in_flight = 0
    max_in_flight = 0
    starts: list[float] = []

    class FakeResponse:
        status_code = 200
        text = ""

        def json(self):
            return {"ok": True}

    class FakeClient:
        async def get(self, url, params=None):
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            starts.append(time.monotonic())
            try:
                await asyncio.sleep(0.6)
                return FakeResponse()
            finally:
                in_flight -= 1

    monkeypatch.setattr(finnhub, "client", lambda: FakeClient())

    results = await asyncio.gather(
        *[finnhub._get("/quote", {"symbol": f"S{i}"}) for i in range(8)]
    )

    assert results == [{"ok": True}] * 8
    assert 1 < max_in_flight <= finnhub._MAX_CONCURRENCY
    starts.sort()
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert all(gap >= 0.1 for gap in gaps)
