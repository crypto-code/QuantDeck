"""API tests for multi-portfolio, imports, risk, workspaces and macro/breadth endpoints."""
from __future__ import annotations

import pandas as pd
import pytest

from app.services import fred
from app.services.breadth import compute_breadth
from app.services.portfolio import parse_positions_csv
from tests.test_contracts import NUM, NUM_OR_NONE, STR_OR_NONE, check

PORTFOLIO = {"id": int, "name": str, "positions": int, "created_at": STR_OR_NONE}
RISK = {
    "portfolio_id": int, "name": str, "as_of": str,
    "parametric": dict, "historical": dict,
    "correlation": {"symbols": [str], "matrix": list},
    "drawdown": {"series": [{"date": str, "value": NUM_OR_NONE, "drawdown": NUM_OR_NONE}], "max_drawdown": NUM_OR_NONE},
    "risk_attribution": [dict], "return_attribution": [dict],
    "scenarios": [{"name": str, "kind": str, "pnl": NUM_OR_NONE, "pnl_pct": NUM_OR_NONE, "detail": str}],
}
MACRO = {
    "series": [{"id": str, "label": str, "unit": str, "group": str, "value": NUM_OR_NONE,
                "date": STR_OR_NONE, "change": NUM_OR_NONE, "points": [{"date": str, "value": NUM}]}],
    "curve": {"current": [{"tenor": NUM, "series": str, "value": NUM}], "month_ago": list},
    "source": str, "as_of": str,
}
RELEASES = {"events": [{"date": str, "name": str, "kind": str, "source": str, "confirmed": bool}],
            "source": str, "as_of": str, "error?": str}
BREADTH = {"n": int, "advancers": int, "decliners": int, "unchanged": int, "pct_above_sma50": NUM_OR_NONE,
           "pct_above_sma200": NUM_OR_NONE, "new_highs_52w": int, "new_lows_52w": int,
           "ad_line": [{"date": str, "value": int}], "universe": int, "as_of": STR_OR_NONE}
SECTORS = {"sectors": [{"symbol": str, "name": str, "price": NUM_OR_NONE, "1d": NUM_OR_NONE, "1m": NUM_OR_NONE,
                        "ytd": NUM_OR_NONE}], "windows": [str], "as_of": str, "error?": str}
WORKSPACE = {"id": int, "name": str, "layout": dict, "created_at": STR_OR_NONE, "updated_at": STR_OR_NONE}


async def test_multi_portfolio_flow(client):
    r = await client.get("/api/portfolio/portfolios")
    body = r.json()
    check(body, {"portfolios": [PORTFOLIO], "count": int})
    assert [p["name"] for p in body["portfolios"]] == ["Main"]
    main_id = body["portfolios"][0]["id"]

    r = await client.post("/api/portfolio/portfolios", json={"name": "Growth"})
    assert r.status_code == 201
    growth = r.json()["id"]
    await client.post("/api/portfolio", json={"symbol": "AAPL", "shares": 1, "cost_basis": 100})
    await client.post("/api/portfolio", json={"symbol": "NVDA", "shares": 2, "cost_basis": 50, "portfolio_id": growth})

    main = (await client.get("/api/portfolio")).json()
    grow = (await client.get(f"/api/portfolio?portfolio_id={growth}")).json()
    assert [p["symbol"] for p in main["positions"]] == ["AAPL"]
    assert [p["symbol"] for p in grow["positions"]] == ["NVDA"]
    assert (await client.get(f"/api/portfolio/summary?portfolio_id={growth}")).json()["positions"] == 1
    assert (await client.get("/api/portfolio?portfolio_id=99999")).status_code == 404

    assert (await client.patch(f"/api/portfolio/portfolios/{growth}", json={"name": "G2"})).json()["name"] == "G2"
    assert (await client.delete(f"/api/portfolio/portfolios/{growth}")).status_code == 200
    assert (await client.delete(f"/api/portfolio/portfolios/{main_id}")).status_code == 400  # last one


async def test_concurrent_first_load_creates_one_default(client):
    import asyncio

    results = await asyncio.gather(*[client.get("/api/portfolio/portfolios") for _ in range(6)],
                                   client.get("/api/portfolio"), client.get("/api/portfolio/summary"))
    assert all(r.status_code == 200 for r in results)
    assert (await client.get("/api/portfolio/portfolios")).json()["count"] == 1


async def test_csv_import_dry_run_then_commit(client):
    csv = "Ticker,Quantity,Avg Cost,Notes\nAAPL,10,\"$1,000.50\",core\nmsft,5,300,\nBAD SYMBOL!,1,1,\nNVDA,-3,10,\n"
    r = await client.post("/api/portfolio/import/csv", json={"csv": csv, "dry_run": True})
    body = r.json()
    assert r.status_code == 200 and body["dry_run"] is True
    assert [row["symbol"] for row in body["rows"]] == ["AAPL", "MSFT"]
    assert body["rows"][0]["cost_basis"] == pytest.approx(1000.5)
    assert [e["line"] for e in body["errors"]] == [4, 5]
    assert (await client.get("/api/portfolio")).json()["count"] == 0  # nothing written

    # errors block a real import
    assert (await client.post("/api/portfolio/import/csv", json={"csv": csv, "dry_run": False})).status_code == 400
    good = "symbol,shares,cost_basis\nAAPL,10,100\nMSFT,5,300\n"
    r = await client.post("/api/portfolio/import/csv", json={"csv": good, "dry_run": False})
    assert r.json()["count"] == 2
    assert (await client.get("/api/portfolio")).json()["count"] == 2
    r = await client.post("/api/portfolio/import/csv", json={"csv": "symbol,shares\nNVDA,1\n", "dry_run": False, "replace": True})
    assert [p["symbol"] for p in (await client.get("/api/portfolio")).json()["positions"]] == ["NVDA"]


def test_csv_parser_missing_columns():
    out = parse_positions_csv("name,amount\nfoo,1\n")
    assert out["rows"] == [] and "Missing column" in out["errors"][0]["error"]
    assert parse_positions_csv("")["errors"][0]["error"] == "Empty file"


async def test_alpaca_import(client, monkeypatch):
    from app.services import alpaca

    async def fake_positions():
        return [{"symbol": "AAPL", "qty": "3", "avg_entry_price": "150.5", "asset_class": "us_equity"},
                {"symbol": "BTCUSD", "qty": "1", "avg_entry_price": "1", "asset_class": "crypto"}]

    monkeypatch.setattr(alpaca, "get_positions", fake_positions)
    r = await client.post("/api/portfolio/import/alpaca", json={"dry_run": False})
    assert r.status_code == 200 and [x["symbol"] for x in r.json()["rows"]] == ["AAPL"]

    async def broken():
        raise RuntimeError("401")

    monkeypatch.setattr(alpaca, "get_positions", broken)
    assert (await client.post("/api/portfolio/import/alpaca", json={})).status_code == 502


async def test_risk_endpoint(client):
    empty = await client.get("/api/portfolio/risk")
    check(empty.json(), RISK)
    await client.post("/api/portfolio", json={"symbol": "AAPL", "shares": 10, "cost_basis": 100})
    await client.post("/api/portfolio", json={"symbol": "MSFT", "shares": 10, "cost_basis": 100})
    r = await client.get("/api/portfolio/risk")
    assert r.status_code == 200
    body = r.json()
    check(body, RISK)
    assert body["parametric"]["var"] > 0
    assert body["correlation"]["symbols"] == ["AAPL", "MSFT"]
    assert any(s["name"].startswith("Market -10%") for s in body["scenarios"])
    pid = body["portfolio_id"]
    assert (await client.get(f"/api/portfolio/{pid}/risk")).json()["portfolio_id"] == pid
    # summary VaR now comes from the shrunk covariance
    assert (await client.get("/api/portfolio/summary")).json()["var_1d_95"] > 0


async def test_workspaces_crud(client):
    r = await client.post("/api/workspaces", json={"name": "Morning", "layout": {"tickers": ["AAPL"]}})
    assert r.status_code == 201
    check(r.json(), WORKSPACE)
    wid = r.json()["id"]
    r = await client.patch(f"/api/workspaces/{wid}", json={"layout": {"tickers": ["MSFT"]}})
    assert r.json()["layout"] == {"tickers": ["MSFT"]}
    check((await client.get("/api/workspaces")).json(), {"workspaces": [WORKSPACE], "count": int})
    assert (await client.post("/api/workspaces", json={"name": ""})).status_code == 422
    assert (await client.delete(f"/api/workspaces/{wid}")).status_code == 200
    assert (await client.delete(f"/api/workspaces/{wid}")).status_code == 404


async def test_macro_endpoints(client, monkeypatch):
    monkeypatch.setattr(fred.asyncio, "sleep", _no_sleep)
    r = await client.get("/api/market/macro/history?series=DGS10,VIXCLS,DGS2&days=90")
    assert r.status_code == 200
    body = r.json()
    check(body, MACRO)
    assert {s["id"] for s in body["series"]} == {"DGS10", "VIXCLS", "DGS2"}
    assert body["series"][0]["points"]
    check((await client.get("/api/market/macro/releases")).json(), RELEASES)
    check((await client.get("/api/market/breadth")).json(), BREADTH)
    sectors = (await client.get("/api/market/sectors")).json()
    check(sectors, SECTORS)
    assert len(sectors["sectors"]) == 12


async def _no_sleep(_):
    return None


def test_parse_fred_csv_handles_missing():
    rows = fred.parse_fred_csv("observation_date,DGS10\n2026-01-02,4.1\n2026-01-03,.\n2026-01-05,\n", "DGS10")
    assert rows == [("2026-01-02", 4.1), ("2026-01-03", None), ("2026-01-05", None)]
    with pytest.raises(ValueError):
        fred.parse_fred_csv("<html>error</html>", "DGS10")


def test_static_releases_are_weekdays_and_labelled():
    from datetime import date

    ev = fred.static_releases(date(2026, 1, 1), date(2026, 3, 31))
    assert any(e["kind"] == "fomc" and e["confirmed"] for e in ev)
    assert all(date.fromisoformat(e["date"]).weekday() < 5 for e in ev)
    assert all(e["source"] in ("estimated", "federalreserve.gov") for e in ev)


def test_compute_breadth():
    idx = pd.bdate_range("2025-01-01", periods=260)
    up = pd.Series(range(1, 261), index=idx, dtype=float)
    down = pd.Series(range(260, 0, -1), index=idx, dtype=float)
    out = compute_breadth(pd.DataFrame({"UP": up, "DN": down}))
    assert (out["advancers"], out["decliners"]) == (1, 1)
    assert out["pct_above_sma200"] == 50.0
    assert (out["new_highs_52w"], out["new_lows_52w"]) == (1, 1)
    assert compute_breadth(pd.DataFrame())["n"] == 0
