"""API <-> frontend contract tests.

Each SPEC mirrors an interface in frontend/src/lib/types.ts. If a backend response drops,
renames or retypes a key the UI reads, these fail - this is the class of bug that left
the Portfolio page blank (`summary.beta` vs `portfolio_beta`) and Filings/Calendar/Model
health empty (`items` vs `filings`/`events`/`horizons`).

Spec mini-language:
    "key": type | (type, ...)      required key with one of the allowed types (None = nullable)
    "key?": ...                    optional key
    "key": [SPEC]                  list whose items match SPEC
    "key": {SPEC}                  nested object
"""
from __future__ import annotations

import json

import pytest

NUM = (int, float)
NUM_OR_NONE = (int, float, type(None))
STR_OR_NONE = (str, type(None))


def check(value, spec, path="$"):
    if isinstance(spec, list):
        assert isinstance(value, list), f"{path}: expected list, got {type(value).__name__}"
        for i, item in enumerate(value):
            check(item, spec[0], f"{path}[{i}]")
        return
    if isinstance(spec, dict):
        assert isinstance(value, dict), f"{path}: expected object, got {type(value).__name__}"
        for raw_key, sub in spec.items():
            optional = raw_key.endswith("?")
            key = raw_key.rstrip("?")
            if key not in value:
                assert optional, f"{path}.{key}: missing (keys present: {sorted(value)})"
                continue
            check(value[key], sub, f"{path}.{key}")
        return
    allowed = spec if isinstance(spec, tuple) else (spec,)
    # bool is an int subclass; never let it satisfy a numeric slot
    ok = isinstance(value, allowed) and not (isinstance(value, bool) and bool not in allowed)
    assert ok, f"{path}: expected {[t.__name__ for t in allowed]}, got {type(value).__name__} ({value!r})"


# -- specs (mirror frontend/src/lib/types.ts) ----------------------------------

PORTFOLIO_POSITION = {
    "id": int, "symbol": str, "shares": NUM, "cost_basis": NUM, "cost_total": NUM,
    "notes": str, "opened_at": STR_OR_NONE, "updated_at": STR_OR_NONE,
    "current_price": NUM_OR_NONE, "market_value": NUM_OR_NONE, "pnl_dollar": NUM_OR_NONE,
    "pnl_pct": NUM_OR_NONE, "beta": NUM_OR_NONE, "daily_vol": NUM_OR_NONE,
    "beta_adj_exposure": NUM_OR_NONE, "weight_pct": NUM_OR_NONE,
}
PORTFOLIO_LIST = {"positions": [PORTFOLIO_POSITION], "count": int}
PORTFOLIO_SUMMARY = {
    "total_market_value": NUM, "total_cost": NUM, "total_pnl_dollar": NUM,
    "total_pnl_pct": NUM_OR_NONE, "portfolio_beta": NUM_OR_NONE, "var_1d_95": NUM_OR_NONE,
    "positions": int, "top_gainer": STR_OR_NONE, "top_loser": STR_OR_NONE,
}
POSITION_MUTATION = {"id": int, "symbol": str, "shares": NUM, "cost_basis": NUM}

OPTION_CONTRACT = {
    "strike": NUM_OR_NONE, "lastPrice": NUM_OR_NONE, "bid": NUM_OR_NONE, "ask": NUM_OR_NONE,
    "volume": NUM_OR_NONE, "openInterest": NUM_OR_NONE, "impliedVolatility": NUM_OR_NONE,
    "inTheMoney": bool,
    "delta?": NUM_OR_NONE, "gamma?": NUM_OR_NONE, "vega?": NUM_OR_NONE, "theta?": NUM_OR_NONE,
    "rho?": NUM_OR_NONE, "iv_source?": STR_OR_NONE, "unusual?": bool,
}
OPTIONS_CHAIN = {
    "symbol": str, "expiry?": str, "expiries": [str], "calls": [OPTION_CONTRACT],
    "puts": [OPTION_CONTRACT], "spot?": NUM_OR_NONE, "as_of?": str, "source?": str,
    "delayed?": bool, "error?": str, "rate?": NUM, "dividend_yield?": NUM, "rate_source?": str,
}

PEER_ITEM = {
    "symbol": str, "name": str, "is_subject?": bool, "market_cap": NUM_OR_NONE,
    "pe_ttm": NUM_OR_NONE, "pb": NUM_OR_NONE, "ps": NUM_OR_NONE, "ev_to_ebitda": NUM_OR_NONE,
    "revenue_growth": NUM_OR_NONE, "profit_margin": NUM_OR_NONE, "roe": NUM_OR_NONE,
    "beta": NUM_OR_NONE,
}
PEERS = {"symbol": str, "sector": str, "peers": [PEER_ITEM], "ranks": dict}

OWNERSHIP = {
    "symbol": str,
    "major_holders": [{"label": str, "value": NUM_OR_NONE, "kind": str}],
    "institutional": [{
        "holder": str, "shares": NUM_OR_NONE, "pct_out": NUM_OR_NONE, "pct_change": NUM_OR_NONE,
        "value": NUM_OR_NONE, "date": STR_OR_NONE,
    }],
    "insider_transactions": [{
        "insider": str, "relation": str, "date": STR_OR_NONE, "transaction": str,
        "ownership": str, "shares": NUM_OR_NONE, "value": NUM_OR_NONE,
    }],
    "as_of": str,
    "error?": str,
}

FILINGS = {
    "symbol": str, "count": int,
    "filings": [{
        "form": str, "filingDate": str, "reportDate": str, "primaryDocument": str,
        "description": str, "url": str, "accessionNumber": str,
    }],
}

CALENDAR = {
    "as_of": str,
    "events": [{
        "symbol": str, "name": str, "date": str, "eps_estimate": NUM_OR_NONE,
        "revenue_estimate": NUM_OR_NONE, "confirmed": bool,
    }],
}

MONITORING = {
    "status": str,
    "horizons": [{
        "horizon": int, "rolling_ic": NUM_OR_NONE, "rolling_hit": NUM_OR_NONE,
        "baseline_ic": NUM_OR_NONE, "degraded": bool, "status?": str, "error?": str,
    }],
}


# -- fixtures -----------------------------------------------------------------

@pytest.fixture()
async def seeded(session_factory):
    from app.models import FundamentalSnapshot, Ticker

    async with session_factory() as s:
        for sym, name, cap, pe in [("AAPL", "Apple Inc.", 3e12, 30.0), ("MSFT", "Microsoft", 2.8e12, 33.0),
                                   ("NVDA", "NVIDIA", 2.5e12, None)]:
            s.add(Ticker(symbol=sym, name=sym, sector="Technology", exchange=""))
            s.add(FundamentalSnapshot(symbol=sym, source="test", payload_json={
                "name": name, "sector": "Technology", "market_cap": cap, "pe_ttm": pe, "beta": 1.1,
            }))
        await s.commit()


# -- tests --------------------------------------------------------------------

async def test_portfolio_contract(client):
    r = await client.get("/api/portfolio")
    assert r.status_code == 200
    check(r.json(), PORTFOLIO_LIST)
    assert r.json()["positions"] == []

    r = await client.get("/api/portfolio/summary")
    check(r.json(), PORTFOLIO_SUMMARY)
    assert r.json()["positions"] == 0

    a = await client.post("/api/portfolio", json={"symbol": "AAPL", "shares": 10, "cost_basis": 100})
    assert a.status_code == 201
    check(a.json(), POSITION_MUTATION)
    await client.post("/api/portfolio", json={"symbol": "MSFT", "shares": 5, "cost_basis": 120})

    r = await client.get("/api/portfolio")
    body = r.json()
    check(body, PORTFOLIO_LIST)
    assert body["count"] == 2
    aapl = next(p for p in body["positions"] if p["symbol"] == "AAPL")
    # weight/pnl are percents (UI renders them without *100)
    assert aapl["pnl_pct"] == pytest.approx(10.0)
    assert sum(p["weight_pct"] for p in body["positions"]) == pytest.approx(100.0)

    r = await client.get("/api/portfolio/summary")
    s = r.json()
    check(s, PORTFOLIO_SUMMARY)
    assert s["positions"] == 2 and s["portfolio_beta"] is not None and s["var_1d_95"] is not None

    r = await client.patch(f"/api/portfolio/{a.json()['id']}", json={"shares": 12})
    check(r.json(), POSITION_MUTATION)
    assert (await client.delete(f"/api/portfolio/{a.json()['id']}")).status_code == 200


async def test_options_contract(client):
    r = await client.get("/api/tickers/AAPL/options")
    assert r.status_code == 200
    check(r.json(), OPTIONS_CHAIN)
    call = r.json()["calls"][0]
    assert call["openInterest"] is None  # nullable survives
    assert 0.5 < call["delta"] < 1.0 and call["iv_source"] == "yfinance"
    assert r.json()["rate"] == pytest.approx(0.04)


async def test_peers_contract(client, seeded):
    r = await client.get("/api/tickers/AAPL/peers")
    assert r.status_code == 200
    body = r.json()
    check(body, PEERS)
    subject = [p for p in body["peers"] if p.get("is_subject")]
    assert [p["symbol"] for p in subject] == ["AAPL"]
    assert subject[0]["name"] == "Apple Inc."  # snapshot name, not the symbol placeholder
    for v in body["ranks"].values():
        assert v is None or 0 <= v <= 100  # already a percentile - UI must not scale it


async def test_ownership_contract(client):
    r = await client.get("/api/tickers/AAPL/ownership")
    assert r.status_code == 200
    check(r.json(), OWNERSHIP)


async def test_filings_contract(client):
    r = await client.get("/api/tickers/AAPL/filings")
    assert r.status_code == 200
    check(r.json(), FILINGS)
    assert r.json()["count"] == 1


async def test_calendar_contract(client, seeded):
    r = await client.get("/api/market/calendar")
    assert r.status_code == 200
    body = r.json()
    check(body, CALENDAR)
    assert len(body["events"]) == 1


async def test_monitoring_contract(client, tmp_path, monkeypatch):
    from app.config import settings

    (tmp_path / "ensemble_h5.json").write_text(json.dumps({
        "ensemble": {"val": {"ic": 0.06}, "test": {"ic": 0.04, "hit": 0.53}},
        "slices": [{"from": "2030-01-01", "to": "2030-02-01", "ic": 0.05, "hit": 0.52, "n": 100}],
    }))
    monkeypatch.setattr(settings, "model_dir", tmp_path)
    r = await client.get("/api/ml/monitoring")
    assert r.status_code == 200
    body = r.json()
    check(body, MONITORING)
    by_h = {h["horizon"]: h for h in body["horizons"]}
    assert by_h[1].get("status") == "no_model" and by_h[1]["rolling_ic"] is None
    assert by_h[5]["rolling_ic"] == pytest.approx(0.05)


def test_check_helper_rejects_mismatch():
    with pytest.raises(AssertionError):
        check({"items": []}, CALENDAR)
    with pytest.raises(AssertionError):
        check({"x": True}, {"x": NUM})
