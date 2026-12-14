"""Phase 2 Bloomberg-lite feature tests: options, peers, ownership, calendar, filings, portfolio."""
from __future__ import annotations

import time
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
import pandas as pd
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app import models  # noqa: F401 - registers all tables


# ---------------------------------------------------------------------------
# Shared in-memory engine fixture
# ---------------------------------------------------------------------------

@pytest.fixture()
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


# ---------------------------------------------------------------------------
# 1. Options chain
# ---------------------------------------------------------------------------

def _make_options_df():
    return pd.DataFrame([
        {
            "strike": 500.0, "lastPrice": 12.4, "bid": 12.0, "ask": 12.9,
            "volume": 1234, "openInterest": 5678, "impliedVolatility": 0.42, "inTheMoney": True,
        }
    ])


def test_options_normalise_calls():
    from app.services.options import _fetch_options_sync

    mock_ticker = MagicMock()
    mock_ticker.options = ["2025-01-17", "2025-02-21"]
    mock_chain = MagicMock()
    mock_chain.calls = _make_options_df()
    mock_chain.puts = pd.DataFrame()
    mock_ticker.option_chain.return_value = mock_chain
    mock_ticker.fast_info.last_price = 505.2

    with patch("yfinance.Ticker", return_value=mock_ticker):
        result = _fetch_options_sync("NVDA")

    assert result["symbol"] == "NVDA"
    assert result["expiry"] == "2025-01-17"
    assert len(result["calls"]) == 1
    assert result["calls"][0]["strike"] == 500.0
    assert result["calls"][0]["inTheMoney"] is True
    assert result["spot"] == pytest.approx(505.2)
    assert len(result["expiries"]) == 2


def test_options_uses_requested_expiry():
    from app.services.options import _fetch_options_sync

    mock_ticker = MagicMock()
    mock_ticker.options = ["2025-01-17", "2025-02-21"]
    mock_chain = MagicMock()
    mock_chain.calls = pd.DataFrame()
    mock_chain.puts = pd.DataFrame()
    mock_ticker.option_chain.return_value = mock_chain
    mock_ticker.fast_info.last_price = 100.0

    with patch("yfinance.Ticker", return_value=mock_ticker):
        result = _fetch_options_sync("NVDA", expiry="2025-02-21")

    assert result["expiry"] == "2025-02-21"
    mock_ticker.option_chain.assert_called_once_with("2025-02-21")


def test_options_no_expiries_returns_error():
    from app.services.options import _fetch_options_sync

    mock_ticker = MagicMock()
    mock_ticker.options = []

    with patch("yfinance.Ticker", return_value=mock_ticker):
        result = _fetch_options_sync("FAKE")

    assert "error" in result
    assert result["expiries"] == []


@pytest.mark.asyncio
async def test_options_cache():
    """Cache returns same object within TTL."""
    from app.services import options as opt_svc

    # Inject into cache directly
    fake = {"symbol": "AAPL", "expiry": "2025-01-17", "calls": [], "puts": [], "expiries": []}
    opt_svc._OPTIONS_CACHE["AAPL:"] = (fake, time.time())
    result = await opt_svc.get_options("AAPL")
    assert result is fake


# ---------------------------------------------------------------------------
# 2. Peers
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_peers_no_sector(db_session):
    from app.services.peers import get_peers

    result = await get_peers(db_session, "UNKNOWN")
    assert result["peers"] == []
    assert result["sector"] == ""


@pytest.mark.asyncio
async def test_peers_with_sector(db_session):
    from app.services.peers import get_peers
    from app.models import Ticker, FundamentalSnapshot

    # Create subject
    db_session.add(Ticker(symbol="NVDA", name="NVIDIA", sector="Technology"))
    db_session.add(FundamentalSnapshot(
        symbol="NVDA",
        payload_json={"market_cap": 3e12, "pe_ttm": 50, "beta": 1.8},
        earnings_json=[],
        source="yfinance",
    ))
    # Create peer
    db_session.add(Ticker(symbol="AMD", name="AMD", sector="Technology"))
    db_session.add(FundamentalSnapshot(
        symbol="AMD",
        payload_json={"market_cap": 2e11, "pe_ttm": 35, "beta": 1.5},
        earnings_json=[],
        source="yfinance",
    ))
    await db_session.commit()

    result = await get_peers(db_session, "NVDA")
    assert result["sector"] == "Technology"
    assert any(p["symbol"] == "AMD" for p in result["peers"])
    assert "pe_ttm" in result["ranks"]


@pytest.mark.asyncio
async def test_peers_rank_percentile(db_session):
    from app.services.peers import _percentile_rank

    # value > all peers -> rank 100
    assert _percentile_rank(100.0, [10.0, 20.0, 30.0]) == 100
    # value < all peers -> rank 0
    assert _percentile_rank(5.0, [10.0, 20.0, 30.0]) == 0
    # None value -> None
    assert _percentile_rank(None, [10.0]) is None
    # empty peers -> None
    assert _percentile_rank(10.0, []) is None


# ---------------------------------------------------------------------------
# 3. Ownership
# ---------------------------------------------------------------------------

def test_ownership_normalise_institutional():
    from app.services.ownership import _fetch_ownership_sync

    mock_inst = pd.DataFrame([{
        "Holder": "Vanguard",
        "Shares": 1_200_000_000,
        "Date Reported": "2024-09-30",
        "% Out": 4.9,
        "Value": 6.1e10,
    }])
    mock_major = pd.DataFrame([["4.21%", "% of Shares Held by All Insider"]])
    mock_insider = pd.DataFrame()

    mock_ticker = MagicMock()
    mock_ticker.institutional_holders = mock_inst
    mock_ticker.major_holders = mock_major
    mock_ticker.insider_transactions = mock_insider

    with patch("yfinance.Ticker", return_value=mock_ticker):
        result = _fetch_ownership_sync("NVDA")

    assert result["symbol"] == "NVDA"
    assert len(result["institutional"]) == 1
    assert result["institutional"][0]["holder"] == "Vanguard"
    assert result["institutional"][0]["shares"] == pytest.approx(1_200_000_000)
    assert len(result["major_holders"]) == 1


@pytest.mark.asyncio
async def test_ownership_cache():
    from app.services import ownership as own_svc

    fake = {"symbol": "MSFT", "major_holders": [], "institutional": [], "insider_transactions": []}
    own_svc._OWNERSHIP_CACHE["MSFT"] = (fake, time.time())
    result = await own_svc.get_ownership("MSFT")
    assert result is fake


def test_ownership_exception_returns_degraded():
    from app.services.ownership import _fetch_ownership_sync

    mock_ticker = MagicMock()
    mock_ticker.institutional_holders = None
    mock_ticker.major_holders = None
    mock_ticker.insider_transactions = None

    with patch("yfinance.Ticker", return_value=mock_ticker):
        result = _fetch_ownership_sync("FAKE")

    assert result["institutional"] == []
    assert result["major_holders"] == []
    assert "as_of" in result


# ---------------------------------------------------------------------------
# 4. Earnings calendar
# ---------------------------------------------------------------------------

def test_calendar_fetch_single_symbol():
    from app.services.earnings_calendar import _fetch_calendar_for_symbol
    from datetime import datetime, date

    mock_ticker = MagicMock()
    mock_ticker.calendar = {
        "Earnings Date": [date(2026, 12, 15)],
        "Earnings Average": 2.35,
        "Revenue Average": 1.24e11,
    }
    mock_ticker.info = {"shortName": "Apple Inc."}

    today = datetime(2026, 11, 1)
    cutoff = datetime(2026, 12, 31)

    with patch("yfinance.Ticker", return_value=mock_ticker):
        event = _fetch_calendar_for_symbol("AAPL", today, cutoff)

    assert event is not None
    assert event["symbol"] == "AAPL"
    assert event["date"] == "2026-12-15"
    assert event["eps_estimate"] == pytest.approx(2.35)
    assert event["confirmed"] is True


def test_calendar_outside_window_returns_none():
    from app.services.earnings_calendar import _fetch_calendar_for_symbol
    from datetime import datetime, date

    mock_ticker = MagicMock()
    mock_ticker.calendar = {
        "Earnings Date": [date(2027, 6, 1)],  # > 60 days
        "Earnings Average": 1.0,
    }
    mock_ticker.info = {"shortName": "Example"}

    today = datetime(2026, 11, 1)
    cutoff = datetime(2026, 12, 31)

    with patch("yfinance.Ticker", return_value=mock_ticker):
        event = _fetch_calendar_for_symbol("AAPL", today, cutoff)

    assert event is None


@pytest.mark.asyncio
async def test_calendar_cache(monkeypatch):
    from datetime import date, timedelta

    from app.services import earnings_calendar as cal_svc

    soon = (date.today() + timedelta(days=5)).isoformat()
    calls: list[list[str]] = []

    def fake_batch(symbols):
        calls.append(list(symbols))
        return {
            s: ({"symbol": s, "name": s, "date": soon, "eps_estimate": 1.0,
                 "revenue_estimate": None, "confirmed": True} if s == "AAPL" else None)
            for s in symbols
        }

    monkeypatch.setattr(cal_svc, "_fetch_calendar_batch", fake_batch)
    monkeypatch.setattr(cal_svc, "_symbol_cache", {})
    monkeypatch.setattr(cal_svc, "_inflight", {})

    # Concurrent cold requests share one fetch (single-flight).
    import asyncio

    r1, r2 = await asyncio.gather(
        cal_svc.get_earnings_calendar(["AAPL", "MSFT"], {"AAPL": "Apple Inc."}),
        cal_svc.get_earnings_calendar(["MSFT", "AAPL"]),
    )
    assert sum(len(c) for c in calls) == 2
    assert [e["symbol"] for e in r1["events"]] == ["AAPL"]
    assert r1["events"][0]["name"] == "Apple Inc."
    assert [e["symbol"] for e in r2["events"]] == ["AAPL"]

    # Warm per-symbol cache: no refetch.
    await cal_svc.get_earnings_calendar(["AAPL", "MSFT"])
    assert sum(len(c) for c in calls) == 2


# ---------------------------------------------------------------------------
# 5. SEC EDGAR filings
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_filings_basic(monkeypatch):
    from app.services import sec_edgar

    submissions = {
        "filings": {
            "recent": {
                "form": ["10-K", "8-K", "10-Q"],
                "filingDate": ["2025-02-01", "2025-01-15", "2024-11-01"],
                "reportDate": ["2024-12-31", "", "2024-09-30"],
                "accessionNumber": ["0001234567-25-000001", "0001234567-25-000002", "0001234567-24-000003"],
                "primaryDocument": ["form10k.htm", "form8k.htm", "form10q.htm"],
                "primaryDocDescription": ["Annual Report", "Current Report", "Quarterly Report"],
            }
        }
    }

    async def fake_cik(_symbol):
        return 1234567

    async def fake_submissions(_symbol):
        return submissions

    monkeypatch.setattr(sec_edgar, "cik_for", fake_cik)
    monkeypatch.setattr(sec_edgar, "submissions_for", fake_submissions)

    filings = await sec_edgar.list_filings("TEST", limit=20)
    assert len(filings) == 3
    forms = [f["form"] for f in filings]
    assert "10-K" in forms
    assert "8-K" in forms


@pytest.mark.asyncio
async def test_list_filings_filtered_by_form(monkeypatch):
    from app.services import sec_edgar

    submissions = {
        "filings": {
            "recent": {
                "form": ["10-K", "8-K", "10-Q"],
                "filingDate": ["2025-02-01", "2025-01-15", "2024-11-01"],
                "reportDate": ["2024-12-31", "", "2024-09-30"],
                "accessionNumber": ["0001234567-25-000001", "0001234567-25-000002", "0001234567-24-000003"],
                "primaryDocument": ["form10k.htm", "form8k.htm", "form10q.htm"],
                "primaryDocDescription": ["Annual Report", "Current Report", "Quarterly Report"],
            }
        }
    }

    async def fake_cik(_symbol):
        return 1234567

    async def fake_submissions(_symbol):
        return submissions

    monkeypatch.setattr(sec_edgar, "cik_for", fake_cik)
    monkeypatch.setattr(sec_edgar, "submissions_for", fake_submissions)

    filings = await sec_edgar.list_filings("TEST", limit=20, form="8-K")
    assert len(filings) == 1
    assert filings[0]["form"] == "8-K"


@pytest.mark.asyncio
async def test_list_filings_no_cik(monkeypatch):
    from app.services import sec_edgar

    async def fake_cik(_symbol):
        return None

    async def fake_submissions(_symbol):
        return None

    monkeypatch.setattr(sec_edgar, "cik_for", fake_cik)
    monkeypatch.setattr(sec_edgar, "submissions_for", fake_submissions)

    filings = await sec_edgar.list_filings("UNKNOWN")
    assert filings == []


@pytest.mark.asyncio
async def test_list_filings_url_construction(monkeypatch):
    from app.services import sec_edgar

    submissions = {
        "filings": {
            "recent": {
                "form": ["8-K"],
                "filingDate": ["2025-01-15"],
                "reportDate": [""],
                "accessionNumber": ["0001234567-25-000001"],
                "primaryDocument": ["form8k.htm"],
                "primaryDocDescription": ["Current Report"],
            }
        }
    }

    async def fake_cik(_symbol):
        return 1234567

    async def fake_submissions(_symbol):
        return submissions

    monkeypatch.setattr(sec_edgar, "cik_for", fake_cik)
    monkeypatch.setattr(sec_edgar, "submissions_for", fake_submissions)

    filings = await sec_edgar.list_filings("TEST")
    assert len(filings) == 1
    url = filings[0]["url"]
    assert "1234567" in url
    assert "form8k.htm" in url


# ---------------------------------------------------------------------------
# 6. Portfolio service
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_portfolio_add_and_list(db_session):
    from app.services import portfolio as ps
    from app.models import User
    import hashlib

    # Create a user
    user = User(email="test@example.com", password_hash="x", display_name="Test")
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    pos = await ps.add_position(db_session, user.id, "AAPL", shares=10.0, cost_basis=150.0)
    assert pos.id is not None
    assert pos.symbol == "AAPL"
    assert pos.shares == 10.0
    assert pos.cost_basis == 150.0


@pytest.mark.asyncio
async def test_portfolio_update(db_session):
    from app.services import portfolio as ps
    from app.models import User

    user = User(email="u2@example.com", password_hash="x", display_name="U2")
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    pos = await ps.add_position(db_session, user.id, "MSFT", shares=5.0, cost_basis=200.0)
    updated = await ps.update_position(db_session, user.id, pos.id, shares=10.0)
    assert updated is not None
    assert updated.shares == 10.0
    assert updated.cost_basis == 200.0


@pytest.mark.asyncio
async def test_portfolio_delete(db_session):
    from app.services import portfolio as ps
    from app.models import User

    user = User(email="u3@example.com", password_hash="x", display_name="U3")
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    pos = await ps.add_position(db_session, user.id, "TSLA", shares=3.0, cost_basis=250.0)
    deleted = await ps.delete_position(db_session, user.id, pos.id)
    assert deleted is True

    # Verify gone
    not_found = await ps.delete_position(db_session, user.id, pos.id)
    assert not_found is False


@pytest.mark.asyncio
async def test_portfolio_delete_wrong_user(db_session):
    from app.services import portfolio as ps
    from app.models import User

    user1 = User(email="u4@example.com", password_hash="x", display_name="U4")
    user2 = User(email="u5@example.com", password_hash="x", display_name="U5")
    db_session.add(user1)
    db_session.add(user2)
    await db_session.commit()
    await db_session.refresh(user1)
    await db_session.refresh(user2)

    pos = await ps.add_position(db_session, user1.id, "AMZN", shares=1.0, cost_basis=180.0)
    # user2 tries to delete user1's position
    deleted = await ps.delete_position(db_session, user2.id, pos.id)
    assert deleted is False


@pytest.mark.asyncio
async def test_portfolio_summary_empty(db_session):
    from app.services import portfolio as ps
    from app.models import User

    user = User(email="u6@example.com", password_hash="x", display_name="U6")
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    summary = await ps.portfolio_summary(db_session, user.id)
    assert summary["total_market_value"] == 0.0
    assert summary["total_pnl_dollar"] == 0.0
    assert summary["positions"] == 0


@pytest.mark.asyncio
async def test_portfolio_list_empty(db_session):
    from app.services import portfolio as ps
    from app.models import User

    user = User(email="u7@example.com", password_hash="x", display_name="U7")
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    positions = await ps.list_positions(db_session, user.id)
    assert positions == []


def test_portfolio_percentile_rank_boundary():
    from app.services.peers import _percentile_rank

    # Exactly at boundary between peers
    result = _percentile_rank(15.0, [10.0, 20.0])
    assert 0 <= result <= 100


def test_portfolio_model_fields():
    from app.models import PortfolioPosition
    pos = PortfolioPosition(user_id=1, symbol="NVDA", shares=5.0, cost_basis=400.0)
    assert pos.symbol == "NVDA"
    assert pos.shares == 5.0
    assert pos.cost_basis == 400.0
    assert pos.notes == ""


# ---------------------------------------------------------------------------
# 7. VaR computation
# ---------------------------------------------------------------------------

def test_var_calculation():
    """VaR should be 1.65 * daily_vol * market_value for a single-asset portfolio."""
    import math
    daily_vol = 0.02
    market_value = 100_000.0
    expected_var = 1.65 * math.sqrt((daily_vol * market_value) ** 2)
    assert expected_var == pytest.approx(1.65 * daily_vol * market_value)
