"""Shared fixtures: in-memory DB, authenticated ASGI client, and network stubs.

The `client` fixture drives the real FastAPI app (routers, dependencies, serialization)
without running its lifespan (no scheduler, no quote hub) and with every outbound data
provider replaced by deterministic fakes via `no_network`.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app import models  # noqa: F401 — registers all tables


@pytest.fixture()
async def session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # one shared connection so every session sees the same DB
    )
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture()
async def test_user(session_factory) -> models.User:
    async with session_factory() as session:
        user = models.User(email="tester@example.com", password_hash="x", display_name="Tester")
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


def _fake_closes(symbol: str, n: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(abs(hash(symbol)) % 2**32)
    rets = rng.normal(0.0004, 0.015, n)
    close = 100 * np.exp(np.cumsum(rets))
    idx = pd.bdate_range(end=date.today(), periods=n)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1e6}, index=idx)


@pytest.fixture()
def no_network(monkeypatch):
    """Replace every outbound data source with deterministic fakes."""
    from app.services import bars as bars_service
    from app.services import cache as cache_mod
    from app.services import earnings_calendar, options, ownership, quotes, sec_edgar

    cache_mod.cache.clear()
    monkeypatch.setattr(options, "_OPTIONS_CACHE", {})
    monkeypatch.setattr(options, "_RATE_CACHE", {})
    monkeypatch.setattr(options, "_fetch_rate_sync", lambda: 0.04)
    monkeypatch.setattr(earnings_calendar, "_symbol_cache", {})
    monkeypatch.setattr(earnings_calendar, "_inflight", {})

    async def fake_quotes(session, symbols):
        return {s: {"symbol": s, "price": 110.0, "change": 1.0, "change_pct": 0.9} for s in symbols}

    async def fake_load_daily_frame(session, symbol, years=2):
        return _fake_closes(symbol)

    async def fake_ensure_daily_bars(session, symbol, years=2):
        return 0

    def fake_options(symbol, expiry=None):
        return {
            "symbol": symbol, "expiry": "2030-01-18", "expiries": ["2030-01-18"],
            "calls": [{"strike": 100.0, "lastPrice": 12.0, "bid": 11.8, "ask": 12.2, "volume": 10.0,
                       "openInterest": None, "impliedVolatility": 0.3, "inTheMoney": True}],
            "puts": [], "spot": 110.0, "as_of": "2030-01-01T00:00:00Z",
        }

    def fake_ownership(symbol):
        return {
            "symbol": symbol,
            "major_holders": [{"label": "Held by institutions", "value": 0.66, "kind": "pct"}],
            "institutional": [{"holder": "Vanguard", "shares": 1e9, "pct_out": 0.08, "pct_change": 0.01,
                               "value": 3e11, "date": "2030-01-01"}],
            "insider_transactions": [{"insider": "DOE JANE", "relation": "Officer", "date": "2030-01-02",
                                      "transaction": "Sale at price 100", "ownership": "D",
                                      "shares": 1000.0, "value": 100000.0}],
            "as_of": "2030-01-01T00:00:00Z",
        }

    async def fake_filings(symbol, limit=20, form=None):
        return [{"form": "10-K", "filingDate": "2030-01-01", "reportDate": "2029-12-31",
                 "primaryDocument": "a.htm", "description": "Annual report",
                 "url": "https://www.sec.gov/Archives/a.htm", "accessionNumber": "0000000000-30-000001"}]

    soon = (date.today() + timedelta(days=3)).isoformat()

    def fake_calendar_batch(symbols):
        return {s: ({"symbol": s, "name": s, "date": soon, "eps_estimate": 1.2, "revenue_estimate": None,
                     "confirmed": False} if i == 0 else None) for i, s in enumerate(symbols)}

    monkeypatch.setattr(quotes, "get_quotes", fake_quotes)
    monkeypatch.setattr(bars_service, "load_daily_frame", fake_load_daily_frame)
    monkeypatch.setattr(bars_service, "ensure_daily_bars", fake_ensure_daily_bars)
    monkeypatch.setattr(options, "_fetch_options_sync", fake_options)
    monkeypatch.setattr(ownership, "_fetch_ownership_sync", fake_ownership)
    monkeypatch.setattr(sec_edgar, "list_filings", fake_filings)
    monkeypatch.setattr(earnings_calendar, "_fetch_calendar_batch", fake_calendar_batch)

    from app.services import breadth, fred

    async def fake_fred_series(client, series_id, start):
        days = pd.bdate_range(end=date.today(), periods=300)
        base = {"VIXCLS": 18.0, "DGS3MO": 4.3, "DGS2": 4.0, "DGS10": 4.4, "DGS30": 4.6}.get(series_id, 1.0)
        rng = np.random.default_rng(len(series_id))
        vals = base + np.cumsum(rng.normal(0, 0.03, len(days)))
        return [(d.date().isoformat(), float(v)) for d, v in zip(days, vals)]

    def fake_sector_closes():
        cols = {sym: _fake_closes(sym)["close"] for sym, _ in breadth.SECTOR_ETFS + [("SPY", "")]}
        return pd.DataFrame(cols)

    monkeypatch.setattr(fred, "_fetch_series", fake_fred_series)
    monkeypatch.setattr(breadth, "_fetch_sector_closes_sync", fake_sector_closes)
    yield


@pytest.fixture()
async def client(session_factory, test_user, no_network) -> AsyncIterator[httpx.AsyncClient]:
    from app.db import get_session
    from app.deps import get_current_user, get_optional_user
    from app.main import app

    async def _session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def _user() -> models.User:
        return test_user

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_optional_user] = _user
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
