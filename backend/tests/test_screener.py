from __future__ import annotations

import json
import math
from collections.abc import AsyncIterator
from datetime import timedelta

import httpx
import pandas as pd
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.services import screener
from app.utils import utcnow


# ── unit: apply_filters ──────────────────────────────────────────────────────


def _frame() -> pd.DataFrame:
    df = screener.empty_frame()
    rows = [
        {"symbol": "AAA", "name": "Alpha Inc", "sector": "Technology", "market_cap": 3e12, "pe_ttm": 30.0, "roe": 0.4},
        {"symbol": "BBB", "name": "Beta Corp", "sector": "Energy", "market_cap": 5e10, "pe_ttm": 8.0, "roe": 0.1},
        {"symbol": "CCC", "name": "Gamma Ltd", "sector": "Technology", "market_cap": 2e11, "pe_ttm": math.nan, "roe": 0.2},
        {"symbol": "DDD", "name": "Delta Co", "sector": "Health Care", "market_cap": 1e9, "pe_ttm": 15.0, "roe": math.nan},
    ]
    return pd.concat([df, pd.DataFrame(rows)], ignore_index=True)


def test_bands_min_max():
    out = screener.apply_filters(_frame(), {"bands": {"pe_ttm": {"min": 10, "max": 40}}})
    assert set(out["symbol"]) == {"AAA", "DDD"}
    out = screener.apply_filters(_frame(), {"bands": {"pe_ttm": {"min": None, "max": 10}}})
    assert list(out["symbol"]) == ["BBB"]


def test_nan_only_excluded_when_bounded():
    df = _frame()
    assert len(screener.apply_filters(df, {})) == 4
    assert len(screener.apply_filters(df, {"bands": {"pe_ttm": {"min": None, "max": None}}})) == 4
    out = screener.apply_filters(df, {"bands": {"roe": {"min": 0}}})
    assert "DDD" not in set(out["symbol"]) and len(out) == 3


def test_sector_and_search():
    out = screener.apply_filters(_frame(), {"sectors": ["technology"]})
    assert set(out["symbol"]) == {"AAA", "CCC"}
    out = screener.apply_filters(_frame(), {"search": "gamma"})
    assert list(out["symbol"]) == ["CCC"]


def test_sort_and_limit():
    out = screener.apply_filters(_frame(), {"sort": "pe_ttm", "desc": False, "limit": 2})
    assert list(out["symbol"]) == ["BBB", "DDD"]
    out = screener.apply_filters(_frame(), {"sort": "pe_ttm", "desc": True})
    assert list(out["symbol"])[-1] == "CCC"  # NaN last
    out = screener.apply_filters(_frame(), {})  # default market_cap desc
    assert list(out["symbol"]) == ["AAA", "CCC", "BBB", "DDD"]
    out = screener.apply_filters(_frame(), {"sort": "symbol", "desc": False})
    assert list(out["symbol"]) == ["AAA", "BBB", "CCC", "DDD"]


def test_unknown_field_errors():
    with pytest.raises(ValueError):
        screener.apply_filters(_frame(), {"bands": {"nope": {"min": 1}}})
    with pytest.raises(ValueError):
        screener.apply_filters(_frame(), {"sort": "nope"})
    with pytest.raises(ValueError):
        screener.apply_filters(_frame(), {"bands": {"pe_ttm": {"min": "abc"}}})


def test_frame_to_rows_json_safe():
    rows = screener.frame_to_rows(_frame())
    json.dumps(rows, allow_nan=False)
    ccc = next(r for r in rows if r["symbol"] == "CCC")
    assert ccc["pe_ttm"] is None
    assert set(rows[0]) == set(screener.FIELDS)


# ── API ──────────────────────────────────────────────────────────────────────


async def _seed(session_factory) -> None:
    now = utcnow()
    async with session_factory() as s:
        specs = [
            ("AAA", "Technology", 3e12, 30.0, 0.0010),
            ("BBB", "Energy", 5e10, 8.0, -0.0005),
            ("CCC", "Technology", 2e11, 20.0, 0.0002),
        ]
        for sym, sector, mc, pe, drift in specs:
            s.add(models.Ticker(symbol=sym, name=f"{sym} Inc", exchange="NASDAQ", sector=sector))
            s.add(models.FundamentalSnapshot(
                symbol=sym, payload_json={"market_cap": mc, "pe_ttm": pe, "name": f"{sym} Inc",
                                          "sector": sector, "dividend_yield": 0.01},
            ))
            price = 100.0
            for i in range(260):
                price *= 1 + drift
                s.add(models.Bar(symbol=sym, timeframe="1d", ts=now - timedelta(days=259 - i), close=price))
        s.add(models.TickerSignalDaily(symbol="AAA", date="2026-01-01", sentiment_ema_7=0.1))
        s.add(models.TickerSignalDaily(symbol="AAA", date="2026-01-02", sentiment_ema_7=0.3))
        s.add(models.PredictionCache(symbol="AAA", horizon=5, payload_json={"expected_return": 0.012}))
        other = models.User(email="other@example.com", password_hash="x")
        s.add(other)
        await s.commit()


@pytest.fixture()
async def api(session_factory, test_user) -> AsyncIterator[httpx.AsyncClient]:
    from app.db import get_session
    from app.deps import get_current_user, get_optional_user
    from app.routers.screener import router
    from app.services.cache import cache

    cache.clear()
    await _seed(session_factory)
    app = FastAPI()
    app.include_router(router)
    state = {"user": test_user}

    async def _session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def _user() -> models.User:
        return state["user"]

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_optional_user] = _user
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.state = state  # type: ignore[attr-defined]
        yield c
    cache.clear()


async def test_fields(api):
    r = await api.get("/api/market/screen/fields")
    assert r.status_code == 200
    fields = r.json()["fields"]
    assert fields["pe_ttm"]["kind"] == "ratio" and "label" in fields["pe_ttm"] and "group" in fields["pe_ttm"]


async def test_screen_post(api):
    r = await api.post("/api/market/screen", json={"sectors": ["Technology"], "sort": "market_cap"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"rows", "count", "total", "as_of"}
    assert body["total"] == 3 and body["count"] == 2
    assert [row["symbol"] for row in body["rows"]] == ["AAA", "CCC"]
    aaa = body["rows"][0]
    assert aaa["sentiment"] == pytest.approx(0.3)
    assert aaa["forecast_h5"] == pytest.approx(0.012)
    assert aaa["ret_1m"] == pytest.approx(1.001 ** 21 - 1, rel=1e-4)
    assert aaa["mom_12_1"] == pytest.approx(1.001 ** 231 - 1, rel=1e-4)
    r = await api.post("/api/market/screen", json={"bands": {"ret_3m": {"min": 0}}})
    assert {row["symbol"] for row in r.json()["rows"]} == {"AAA", "CCC"}
    r = await api.post("/api/market/screen", json={"bands": {"bogus": {"min": 0}}})
    assert r.status_code == 400


async def test_screen_csv(api):
    filters = json.dumps({"bands": {"pe_ttm": {"max": 25}}, "sort": "symbol", "desc": False})
    r = await api.get("/api/market/screen.csv", params={"filters": filters})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    lines = r.text.strip().splitlines()
    assert lines[0].split(",")[0] == "symbol"
    assert [ln.split(",")[0] for ln in lines[1:]] == ["BBB", "CCC"]
    r = await api.get("/api/market/screen.csv", params={"filters": "{bad"})
    assert r.status_code == 400


async def test_saved_screens_crud(api, session_factory):
    r = await api.post("/api/screens", json={"name": "Cheap tech", "filters": {"sectors": ["Technology"]}})
    assert r.status_code == 200, r.text
    created = r.json()
    assert set(created) == {"id", "name", "filters", "created_at", "updated_at"}
    sid = created["id"]

    assert (await api.post("/api/screens", json={"name": "", "filters": {}})).status_code == 422
    assert (await api.post("/api/screens", json={"name": "x" * 81, "filters": {}})).status_code == 422
    assert (await api.post("/api/screens", json={"name": "bad", "filters": {"sort": "zzz"}})).status_code == 400

    r = await api.get("/api/screens")
    assert r.json()["count"] == 1 and r.json()["screens"][0]["name"] == "Cheap tech"

    r = await api.patch(f"/api/screens/{sid}", json={"name": "Renamed", "filters": {"bands": {"pe_ttm": {"max": 20}}}})
    assert r.status_code == 200 and r.json()["name"] == "Renamed"
    assert r.json()["filters"]["bands"]["pe_ttm"]["max"] == 20

    # another user cannot see / modify it
    async with session_factory() as s:
        from sqlalchemy import select
        other = (await s.execute(select(models.User).where(models.User.email == "other@example.com"))).scalar_one()
    me = api.state["user"]
    api.state["user"] = other
    assert (await api.get("/api/screens")).json()["count"] == 0
    assert (await api.patch(f"/api/screens/{sid}", json={"name": "hijack"})).status_code == 404
    assert (await api.delete(f"/api/screens/{sid}")).status_code == 404
    api.state["user"] = me

    assert (await api.delete(f"/api/screens/{sid}")).status_code == 200
    assert (await api.get("/api/screens")).json()["count"] == 0
    assert (await api.delete(f"/api/screens/{sid}")).status_code == 404
