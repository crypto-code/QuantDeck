from __future__ import annotations

import json
import math
from datetime import date, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest

from app import models
from app.services import cache as cache_mod
from app.services import earnings, sec_edgar, summarize


@pytest.fixture(autouse=True)
def _clear_cache():
    cache_mod.cache.clear()
    yield
    cache_mod.cache.clear()


# ---------------------------------------------------------------- summarize

@pytest.mark.parametrize(
    "url",
    [
        "http://www.sec.gov/Archives/edgar/data/1/a.htm",
        "https://evil.com/a.htm",
        "https://sec.gov.evil.com/a.htm",
        "https://evilsec.gov/a.htm",
        "https://user@www.sec.gov/a.htm",
        "https://www.sec.gov:8443/a.htm",
        "ftp://www.sec.gov/a.htm",
        "",
    ],
)
def test_summarize_rejects_bad_hosts(url):
    with pytest.raises(ValueError):
        summarize.validate_url(url)


@pytest.mark.parametrize("url", ["https://www.sec.gov/Archives/edgar/data/1/a.htm", "https://sec.gov/x", "https://efts.sec.gov/y"])
def test_summarize_accepts_sec_hosts(url):
    assert summarize.validate_url(url) == url


async def test_summarize_url_rejects_before_network(monkeypatch):
    async def boom(url):  # pragma: no cover - must not be called
        raise AssertionError("network used")

    monkeypatch.setattr(summarize, "_fetch_document", boom)
    with pytest.raises(ValueError):
        await summarize.summarize_url("https://sec.gov.evil.com/doc.htm")


async def test_redirect_to_foreign_host_rejected(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://evil.com/x"})

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(summarize.httpx, "AsyncClient", fake_client)
    with pytest.raises(ValueError):
        await summarize._fetch_document("https://www.sec.gov/a.htm")


SYNTH_HTML = """
<html><head><title>10-K</title><style>.x{}</style></head><body>
<ix:header><ix:hidden>dei:EntityCentralIndexKey 0000000001 XBRL junk value here and more</ix:hidden></ix:header>
<p>Table of Contents</p>
<p>Item 1. Business ............................ 3</p>
<p>This Annual Report contains forward-looking statements within the meaning of the Private Securities Litigation Reform Act of 1995.</p>
<p>Acme Corp designs and sells industrial widgets to manufacturers across North America and Europe.</p>
<p>Revenue from industrial widgets grew strongly during the year as manufacturers expanded widget capacity.</p>
<p>The company expects widget demand from manufacturers to remain strong as factories modernize production lines.</p>
<p>Our headquarters building has a pleasant lobby with several plants and a coffee machine for visitors.</p>
<table><tr><td>Revenue</td><td>1,234</td><td>1,111</td></tr></table>
<p>12</p>
<p>Competition in the widget market is intense, and manufacturers may choose cheaper widget suppliers.</p>
</body></html>
"""


def test_summarize_text_synthetic():
    out = summarize.summarize_text(SYNTH_HTML, 3)
    assert len(out) == 3
    joined = " ".join(out)
    assert "forward-looking" not in joined
    assert "Table of Contents" not in joined
    assert "XBRL" not in joined and "1,234" not in joined
    assert "coffee machine" not in joined  # off-topic sentence has lowest centrality
    # Original document order preserved
    positions = [SYNTH_HTML.index(s[:30]) for s in out]
    assert positions == sorted(positions)


async def test_summarize_url_uses_disk_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(summarize.settings, "cache_dir", tmp_path)
    calls = {"n": 0}

    async def fake_fetch(url):
        calls["n"] += 1
        return SYNTH_HTML

    monkeypatch.setattr(summarize, "_fetch_document", fake_fetch)
    url = "https://www.sec.gov/Archives/edgar/data/1/000000000123000001/a.htm"
    first = await summarize.summarize_url(url, sentences=2)
    second = await summarize.summarize_url(url, sentences=3)
    assert first["cached"] is False and second["cached"] is True
    assert len(first["sentences"]) == 2 and len(second["sentences"]) == 3
    assert first["word_count"] > 0
    assert calls["n"] == 1
    assert (tmp_path / "summaries").is_dir()


# ---------------------------------------------------------------- earnings

def _fake_raw(symbol: str, report_day: date | None = None) -> dict:
    today = date.today()
    hist_idx = pd.to_datetime([today - timedelta(days=d) for d in (300, 210, 120, 30)])
    history = pd.DataFrame(
        {
            "epsActual": [1.0, 1.1, np.nan, 1.3],
            "epsEstimate": [0.9, 1.0, 1.2, 1.2],
            "epsDifference": [0.1, 0.1, np.nan, 0.1],
            "surprisePercent": [0.111, 0.1, np.nan, 0.0833],
        },
        index=hist_idx,
    )
    periods = ["0q", "+1q", "0y", "+1y"]
    est = pd.DataFrame(
        {"avg": [1.4, 1.5, 5.5, np.inf], "low": [1.2, 1.3, 5.0, 5.5], "high": [1.6, 1.7, 6.0, np.nan],
         "yearAgoEps": [1.2, 1.3, 5.0, 5.5], "numberOfAnalysts": np.array([20, 18, 30, 25], dtype=np.int64),
         "growth": [0.1, 0.1, 0.1, np.nan]},
        index=pd.Index(periods, name="period"),
    )
    rev = pd.DataFrame(
        {"avg": np.array([1e9, 1.1e9, 4e9, 4.4e9]), "low": [1, 1, 1, 1], "high": [2, 2, 2, 2],
         "numberOfAnalysts": [5, 5, 5, 5], "yearAgoRevenue": [1, 1, 1, 1], "growth": [0.05, np.nan, 0.1, 0.1]},
        index=pd.Index(periods, name="period"),
    )
    trend = pd.DataFrame(
        {"current": [1.4, 1.5, 5.5, 6.0], "7daysAgo": [1.39, 1.5, 5.4, 6.0], "30daysAgo": [np.nan, 1.4, 5.3, 5.9],
         "60daysAgo": [1.3, 1.4, 5.2, 5.8], "90daysAgo": [1.3, 1.4, 5.2, 5.8]},
        index=pd.Index(periods, name="period"),
    )
    revisions = pd.DataFrame(
        {"upLast7days": np.array([2, 0, 1, 0]), "upLast30days": [3, 1, 2, 0],
         "downLast30days": [0, 1, 0, 2], "downLast7Days": [0, 0, 0, np.nan]},
        index=pd.Index(periods, name="period"),
    )
    dates = None
    if report_day is not None:
        dates = pd.DataFrame(
            {"EPS Estimate": [1.45, 1.2], "Reported EPS": [np.nan, 1.3], "Surprise(%)": [np.nan, 8.33]},
            index=pd.to_datetime([today + timedelta(days=2), report_day]).tz_localize("America/New_York"),
        )
    return {
        "earnings_history": history,
        "earnings_dates": dates,
        "earnings_estimate": est,
        "revenue_estimate": rev,
        "eps_trend": trend,
        "eps_revisions": revisions,
        "calendar": {"Earnings Date": [today + timedelta(days=2)], "Earnings Average": 1.4},
        "_errors": [] if dates is not None else ["earnings_dates: Missing optional dependency 'lxml'."],
    }


async def test_get_earnings_json_safe(monkeypatch):
    monkeypatch.setattr(earnings, "_fetch_earnings_sync", lambda s: _fake_raw(s))
    data = await earnings.get_earnings("aapl")
    json.dumps(data, allow_nan=False)  # raises on NaN/inf or numpy types
    assert data["symbol"] == "AAPL" and data["source"] == "yfinance" and "error" not in data
    assert set(data["estimates"]) == {"current_q", "next_q", "current_y", "next_y"}
    assert data["estimates"]["next_y"]["eps_avg"] is None  # inf
    assert data["estimates"]["current_q"]["n_analysts"] == 20
    assert data["estimates"]["current_q"]["revenue_avg"] == 1e9
    assert data["history"][0]["eps_actual"] == 1.3
    assert math.isclose(data["history"][0]["surprise_pct"], 8.33)
    assert data["history"][1]["eps_actual"] is None
    assert data["eps_trend"][0]["d30"] is None
    assert data["revisions"][3]["down_7d"] is None and data["revisions"][0]["up_7d"] == 2
    assert data["next_date"] == (date.today() + timedelta(days=2)).isoformat()


async def test_get_earnings_error_not_cached(monkeypatch):
    def broken(symbol):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(earnings, "_fetch_earnings_sync", broken)
    data = await earnings.get_earnings("MSFT")
    assert data["error"]
    assert cache_mod.cache.get("earnings:MSFT") is None


async def test_snapshot_and_revision_history(monkeypatch, session_factory):
    monkeypatch.setattr(earnings, "_fetch_earnings_sync", lambda s: _fake_raw(s))
    async with session_factory() as session:
        assert await earnings.snapshot_estimates(session, ["AAPL", "aapl"]) == 1
        assert await earnings.snapshot_estimates(session, ["AAPL"]) == 1  # upsert, no PK clash
        rows = await earnings.revision_history(session, "AAPL")
    assert rows == [{"date": date.today().isoformat(), "current_q_eps": 1.4, "current_y_eps": 5.5}]


async def test_earnings_alerts_dedupe(monkeypatch, session_factory, test_user):
    report_day = date.today() - timedelta(days=1)
    monkeypatch.setattr(earnings, "_fetch_earnings_sync", lambda s: _fake_raw(s, report_day=report_day))
    broadcasts = []

    async def fake_broadcast(user_id, payload):
        broadcasts.append((user_id, payload))

    monkeypatch.setattr(earnings.alert_hub, "broadcast", fake_broadcast)
    async with session_factory() as session:
        session.add(models.WatchlistItem(user_id=test_user.id, symbol="AAPL"))
        await session.commit()
        first = await earnings.earnings_alerts_cycle(session)
        cache_mod.cache.clear()
        second = await earnings.earnings_alerts_cycle(session)
        from sqlalchemy import select

        alerts = list((await session.execute(select(models.Alert))).scalars())
    assert first == 2 and second == 0
    kinds = sorted(a.kind for a in alerts)
    assert kinds == ["earnings", "earnings:surprise"]
    assert len(broadcasts) == 2
    upcoming = next(a for a in alerts if a.kind == "earnings")
    assert (date.today() + timedelta(days=2)).isoformat() in upcoming.message


async def test_earnings_alerts_respect_days_before(monkeypatch, session_factory, test_user):
    monkeypatch.setattr(earnings, "_fetch_earnings_sync", lambda s: _fake_raw(s))
    async with session_factory() as session:
        session.add(models.WatchlistItem(user_id=test_user.id, symbol="AAPL"))
        session.add(models.UserSettings(user_id=test_user.id, alert_prefs_json={"earnings_days_before": 1}))
        await session.commit()
        assert await earnings.earnings_alerts_cycle(session) == 0


# ---------------------------------------------------------------- EDGAR full-text search

EFTS_PAYLOAD = {
    "hits": {
        "total": {"value": 3915, "relation": "eq"},
        "hits": [
            {
                "_id": "0000950170-25-029134:yumc-ex21_1.htm",
                "_source": {
                    "ciks": ["0001673358"],
                    "period_ending": "2024-12-31",
                    "display_names": ["Yum China Holdings, Inc.  (YUMC)  (CIK 0001673358)"],
                    "root_forms": ["10-K"],
                    "file_date": "2025-02-27",
                    "form": "10-K",
                    "adsh": "0000950170-25-029134",
                    "file_type": "EX-21.1",
                    "file_description": "EX-21.1",
                },
            },
            {"_id": "broken", "_source": {}},
            {
                "_id": "0000320193-25-000079:aapl-20250927.htm",
                "_source": {"ciks": ["0000320193"], "display_names": ["Apple Inc.  (AAPL)  (CIK 0000320193)"],
                            "root_forms": ["10-K"], "file_date": "2025-10-31", "form": "10-K",
                            "adsh": "0000320193-25-000079", "file_type": "10-K"},
            },
        ],
    }
}


async def test_full_text_search_mapping(monkeypatch):
    seen = []

    async def fake_request(params):
        seen.append(params)
        return EFTS_PAYLOAD

    monkeypatch.setattr(sec_edgar, "_efts_request", fake_request)
    out = await sec_edgar.full_text_search("supply chain", forms=["10-k"], start="2025-01-01", ciks=[320193], limit=5)
    assert out["query"] == "supply chain" and out["total"] == 3915 and "error" not in out
    assert len(out["hits"]) == 2
    hit = out["hits"][0]
    assert hit["url"] == "https://www.sec.gov/Archives/edgar/data/1673358/000095017025029134/yumc-ex21_1.htm"
    assert hit["company"] == "Yum China Holdings, Inc." and hit["ticker"] == "YUMC"
    assert hit["cik"] == 1673358 and hit["form"] == "10-K" and hit["filed"] == "2025-02-27"
    assert seen[0]["forms"] == "10-K" and seen[0]["ciks"] == "0000320193"
    assert seen[0]["dateRange"] == "custom" and seen[0]["startdt"] == "2025-01-01"
    # cached for 1h
    await sec_edgar.full_text_search("supply chain", forms=["10-k"], start="2025-01-01", ciks=[320193], limit=5)
    assert len(seen) == 1


async def test_full_text_search_error(monkeypatch):
    async def fail(params):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(sec_edgar, "_efts_request", fail)
    out = await sec_edgar.full_text_search("x")
    assert out["hits"] == [] and out["error"]


# ---------------------------------------------------------------- router

async def test_research_router(monkeypatch, session_factory, test_user, no_network):
    from fastapi import FastAPI

    from app.db import get_session
    from app.deps import get_current_user
    from app.routers import research

    monkeypatch.setattr(earnings, "_fetch_earnings_sync", lambda s: _fake_raw(s))

    async def fake_request(params):
        return EFTS_PAYLOAD

    async def fake_cik(symbol):
        return 320193

    monkeypatch.setattr(sec_edgar, "_efts_request", fake_request)
    monkeypatch.setattr(sec_edgar, "cik_for", fake_cik)

    app = FastAPI()
    app.include_router(research.router)

    async def _session():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = lambda: test_user
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/tickers/AAPL/earnings/detail")
        assert r.status_code == 200
        body = r.json()
        assert {"history", "estimates", "eps_trend", "revisions", "next_date", "revision_history", "items"} <= set(body)
        r = await c.get("/api/filings/search", params={"q": "risk", "forms": "10-K,10-Q", "symbol": "AAPL"})
        assert r.status_code == 200 and len(r.json()["hits"]) == 2
        r = await c.get("/api/filings/search", params={"q": "risk", "start": "bad"})
        assert r.status_code == 400
        r = await c.get("/api/filings/summary", params={"url": "https://evil.com/x"})
        assert r.status_code == 400
