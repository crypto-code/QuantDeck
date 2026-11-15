from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app import models  # noqa: F401
from app.services import fundamentals, sec_edgar
from app.services.fundamental_schema import (
    derive_metrics,
    merge_payloads,
    normalize_earnings,
    normalize_finnhub,
    normalize_yahoo_info,
)
from app.services.symbols import profile_candidates


def test_compact_maps_raw_yahoo_keys() -> None:
    payload = fundamentals._compact(
        {
            "longName": "Example Corp",
            "sector": "Technology",
            "marketCap": 1_000_000,
            "trailingPE": 20,
            "priceToBook": 4,
            "priceToSalesTrailing12Months": 5,
            "dividendYield": 2.5,
            "debtToEquity": 50,
            "totalRevenue": 200_000,
            "currentPrice": 100,
        }
    )
    assert payload["name"] == "Example Corp"
    assert payload["sector"] == "Technology"
    assert payload["market_cap"] == 1_000_000
    assert payload["pe_ttm"] == 20
    assert payload["pb"] == 4
    assert payload["ps"] == 5
    assert payload["dividend_yield"] == pytest.approx(0.025)
    assert payload["debt_to_equity"] == pytest.approx(0.5)
    assert payload["price"] == 100


def test_normalize_yahoo_accepts_normalized_keys() -> None:
    payload = normalize_yahoo_info(
        {
            "name": "Normalized Inc",
            "market_cap": 50,
            "eps_ttm": 2,
            "dividend_yield": 0.01,
            "debt_to_equity": 0.4,
        }
    )
    assert payload["name"] == "Normalized Inc"
    assert payload["market_cap"] == 50
    assert payload["eps_ttm"] == 2
    assert payload["dividend_yield"] == 0.01
    assert payload["debt_to_equity"] == 0.4


def test_derive_metrics_builds_ratios() -> None:
    payload = derive_metrics(
        {
            "price": 100,
            "shares_outstanding": 10,
            "book_value": 20,
            "net_income": 50,
            "revenue_ttm": 200,
            "free_cashflow": 20,
            "total_debt": 30,
            "total_cash": 10,
        }
    )
    assert payload["market_cap"] == 1000
    assert payload["total_equity"] == 200
    assert payload["eps_ttm"] == 5
    assert payload["pe_ttm"] == 20
    assert payload["pb"] == 5
    assert payload["ps"] == 5
    assert payload["enterprise_value"] == 1020
    assert payload["fcf_yield"] == pytest.approx(0.02)


def test_merge_payloads_preserves_old_values_when_new_is_empty() -> None:
    merged = merge_payloads(
        {"market_cap": 1000, "name": "Old", "sector": "Tech"},
        {"market_cap": None, "name": "", "industry": "Software"},
    )
    assert merged["market_cap"] == 1000
    assert merged["name"] == "Old"
    assert merged["sector"] == "Tech"
    assert merged["industry"] == "Software"


def test_normalize_finnhub_scales_units_and_margins() -> None:
    payload = normalize_finnhub(
        {
            "name": "Fin Corp",
            "marketCapitalization": 2_000,
            "shareOutstanding": 100,
            "floatingShare": 80,
            "finnhubIndustry": "Software",
        },
        {
            "metric": {
                "peTTM": 15,
                "psTTM": 5,
                "currentDividendYieldTTM": 2.5,
                "revenueGrowthTTMYoy": 10,
                "grossMarginTTM": 60,
                "roeTTM": 20,
                "totalDebt/totalEquityAnnual": 0.3,
            }
        },
        {"price": 20},
        [{"strongBuy": 1, "buy": 2, "hold": 1, "sell": 0, "strongSell": 0}],
    )
    assert payload["market_cap"] == 2_000_000_000
    assert payload["shares_outstanding"] == 100_000_000
    assert payload["float_shares"] == 80_000_000
    assert payload["revenue_ttm"] == 400_000_000
    assert payload["dividend_yield"] == pytest.approx(0.025)
    assert payload["revenue_growth"] == pytest.approx(0.10)
    assert payload["gross_margin"] == pytest.approx(0.60)
    assert payload["debt_to_equity"] == pytest.approx(0.3)
    assert payload["recommendation"] == "buy"
    assert payload["analyst_count"] == 4


def test_normalize_earnings_accepts_finnhub_and_yahoo_keys() -> None:
    rows = normalize_earnings(
        [
            {"date": "2026-02-01", "epsEstimate": 1.2, "epsActual": 1.1},
            {"date": "2026-02-01", "eps_estimate": 9},
            {"date": "2026-05-01", "eps_estimate": 1.4},
        ]
    )
    assert len(rows) == 2
    assert rows[0]["date"] == "2026-05-01"
    assert rows[1]["eps_actual"] == 1.1


def test_goog_alias_candidates() -> None:
    assert profile_candidates("goog") == ["GOOG", "GOOGL"]
    assert profile_candidates("GOOGL") == ["GOOGL", "GOOG"]
    assert profile_candidates("brk.b") == ["BRK-B"]


@pytest.mark.asyncio
async def test_sec_companyfacts_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    facts = {
        "entityName": "Example SEC Corp",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01",
                                "end": "2023-12-31",
                                "val": 100,
                                "form": "10-K",
                                "filed": "2024-02-01",
                            },
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 120,
                                "form": "10-K",
                                "filed": "2025-02-01",
                            },
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 20,
                                "form": "10-K",
                                "filed": "2025-02-01",
                            }
                        ]
                    }
                },
                "GrossProfit": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 60,
                                "form": "10-K",
                                "filed": "2025-02-01",
                            }
                        ]
                    }
                },
                "StockholdersEquity": {
                    "units": {
                        "USD": [
                            {"end": "2024-12-31", "val": 80, "form": "10-K", "filed": "2025-02-01"}
                        ]
                    }
                },
                "Assets": {
                    "units": {
                        "USD": [
                            {"end": "2024-12-31", "val": 200, "form": "10-K", "filed": "2025-02-01"}
                        ]
                    }
                },
                "CashAndCashEquivalentsAtCarryingValue": {
                    "units": {
                        "USD": [
                            {"end": "2024-12-31", "val": 10, "form": "10-K", "filed": "2025-02-01"}
                        ]
                    }
                },
                "LongTermDebtNoncurrent": {
                    "units": {
                        "USD": [
                            {"end": "2024-12-31", "val": 30, "form": "10-K", "filed": "2025-02-01"}
                        ]
                    }
                },
                "NetCashProvidedByUsedInOperatingActivities": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 25,
                                "form": "10-K",
                                "filed": "2025-02-01",
                            }
                        ]
                    }
                },
                "PaymentsToAcquirePropertyPlantAndEquipment": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 5,
                                "form": "10-K",
                                "filed": "2025-02-01",
                            }
                        ]
                    }
                },
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"end": "2025-02-01", "val": 10, "form": "10-K", "filed": "2025-02-01"}
                        ]
                    }
                }
            },
        },
    }

    async def fake_cik(_symbol: str) -> int:
        return 123

    async def fake_json(_url: str, timeout: float = 20.0):
        return facts

    monkeypatch.setattr(sec_edgar, "cik_for", fake_cik)
    monkeypatch.setattr(sec_edgar, "_get_json", fake_json)
    payload = await sec_edgar.fetch_fundamentals("TEST")
    assert payload is not None
    assert payload["revenue_ttm"] == 120
    assert payload["revenue_growth"] == pytest.approx(0.2)
    assert payload["net_income"] == 20
    assert payload["total_equity"] == 80
    assert payload["shares_outstanding"] == 10
    assert payload["book_value"] == 8
    assert payload["eps_ttm"] == 2
    assert payload["gross_margin"] == pytest.approx(0.5)
    assert payload["profit_margin"] == pytest.approx(1 / 6)
    assert payload["roe"] == pytest.approx(0.25)
    assert payload["roa"] == pytest.approx(0.1)
    assert payload["debt_to_equity"] == pytest.approx(0.375)
    assert payload["free_cashflow"] == 20


@pytest.mark.asyncio
async def test_stale_snapshot_is_served_after_provider_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def live(_session, _symbol: str, _refresh: bool):
        return (
            derive_metrics(
                {
                    "name": "Cached Corp",
                    "market_cap": 500,
                    "price": 50,
                    "shares_outstanding": 10,
                }
            ),
            [{"date": "2026-11-01", "eps_estimate": 1.0, "eps_actual": 0.9}],
            ["yfinance"],
            [],
            None,
        )

    async def unavailable(_session, _symbol: str, _refresh: bool):
        return {}, [], [], ["provider timeout"], None

    async with session_factory() as session:
        monkeypatch.setattr(fundamentals, "_fetch_live", live)
        first = await fundamentals.get_fundamentals(session, "AAPL", refresh=True)
        assert first["stale"] is False
        assert first["source"] == "yfinance"
        assert first["market_cap"] == 500
        assert first["earnings"][0]["date"] == "2026-11-01"

        monkeypatch.setattr(fundamentals, "_fetch_live", unavailable)
        second = await fundamentals.get_fundamentals(session, "AAPL", refresh=True)
        assert second["stale"] is True
        assert second["market_cap"] == 500
        assert second["source"] == "yfinance"
        assert "provider timeout" in second["error"]

    await engine.dispose()


@pytest.mark.asyncio
async def test_fresh_snapshot_avoids_provider_call(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    calls = 0

    async def live(_session, _symbol: str, _refresh: bool):
        nonlocal calls
        calls += 1
        return (
            derive_metrics({"name": "Cached Corp", "market_cap": 500, "price": 50}),
            [],
            ["yfinance"],
            [],
            None,
        )

    async with session_factory() as session:
        monkeypatch.setattr(fundamentals, "_fetch_live", live)
        await fundamentals.get_fundamentals(session, "AAPL", refresh=True)
        second = await fundamentals.get_fundamentals(session, "AAPL")
        assert calls == 1
        assert second["stale"] is False
        assert second["as_of"] is not None

    await engine.dispose()
