from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EarningsEvent, Ticker
from app.services import yfinance_client
from app.services.symbols import canonical
from app.utils import safe_float


def _compact(info: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": info.get("longName") or info.get("shortName") or "",
        "sector": info.get("sector") or "",
        "industry": info.get("industry") or "",
        "country": info.get("country") or "",
        "website": info.get("website") or "",
        "employees": info.get("fullTimeEmployees"),
        "description": (info.get("longBusinessSummary") or "")[:2000],
        "market_cap": info.get("marketCap"),
        "enterprise_value": info.get("enterpriseValue"),
        "pe_ttm": safe_float(info.get("trailingPE")),
        "forward_pe": safe_float(info.get("forwardPE")),
        "peg": safe_float(info.get("pegRatio")),
        "pb": safe_float(info.get("priceToBook")),
        "ps": safe_float(info.get("priceToSalesTrailing12Months")),
        "dividend_yield": safe_float(info.get("dividendYield")),
        "beta": safe_float(info.get("beta")),
        "eps_ttm": safe_float(info.get("trailingEps")),
        "eps_forward": safe_float(info.get("forwardEps")),
        "revenue_ttm": info.get("totalRevenue"),
        "revenue_growth": safe_float(info.get("revenueGrowth")),
        "earnings_growth": safe_float(info.get("earningsGrowth")),
        "gross_margin": safe_float(info.get("grossMargins")),
        "operating_margin": safe_float(info.get("operatingMargins")),
        "profit_margin": safe_float(info.get("profitMargins")),
        "roe": safe_float(info.get("returnOnEquity")),
        "roa": safe_float(info.get("returnOnAssets")),
        "debt_to_equity": safe_float(info.get("debtToEquity")),
        "current_ratio": safe_float(info.get("currentRatio")),
        "free_cashflow": info.get("freeCashflow"),
        "target_mean": safe_float(info.get("targetMeanPrice")),
        "target_high": safe_float(info.get("targetHighPrice")),
        "target_low": safe_float(info.get("targetLowPrice")),
        "recommendation": info.get("recommendationKey") or "",
        "analyst_count": info.get("numberOfAnalystOpinions"),
        "fifty_two_week_high": safe_float(info.get("fiftyTwoWeekHigh")),
        "fifty_two_week_low": safe_float(info.get("fiftyTwoWeekLow")),
        "logo": info.get("logo_url") or "",
    }


async def get_fundamentals(session: AsyncSession, symbol: str, refresh: bool = False) -> dict[str, Any]:
    symbol = canonical(symbol)
    info = await yfinance_client.fetch_info(symbol)
    payload = _compact(info)
    if payload["name"] or payload["sector"]:
        ticker = await session.get(Ticker, symbol)
        if ticker is None:
            ticker = Ticker(symbol=symbol)
        ticker.name = payload["name"] or ticker.name
        ticker.sector = payload["sector"] or ticker.sector
        ticker.industry = payload["industry"] or ticker.industry
        ticker.logo = payload["logo"] or ticker.logo
        session.add(ticker)
        await session.commit()
    events = await yfinance_client.fetch_earnings(symbol)
    for event in events:
        stmt = sqlite_insert(EarningsEvent).values(
            symbol=symbol,
            date=str(event["date"])[:10],
            eps_estimate=safe_float(event.get("eps_estimate")),
            eps_actual=safe_float(event.get("eps_actual")),
            revenue_estimate=safe_float(event.get("revenue_estimate")),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "date"],
            set_={
                "eps_estimate": safe_float(event.get("eps_estimate")),
                "eps_actual": safe_float(event.get("eps_actual")),
            },
        )
        await session.execute(stmt)
    await session.commit()
    return {"symbol": symbol, **payload, "earnings": events}


async def earnings_for(session: AsyncSession, symbol: str, limit: int = 8) -> list[dict[str, Any]]:
    symbol = canonical(symbol)
    rows = list(
        (
            await session.execute(
                select(EarningsEvent)
                .where(EarningsEvent.symbol == symbol)
                .order_by(EarningsEvent.date.desc())
                .limit(limit)
            )
        ).scalars()
    )
    today = date.today().isoformat()
    return [
        {
            "date": row.date,
            "eps_estimate": row.eps_estimate,
            "eps_actual": row.eps_actual,
            "upcoming": row.date >= today,
        }
        for row in rows
    ]
