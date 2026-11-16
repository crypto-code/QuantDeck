from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.deps import get_current_user, get_optional_user

from app.models import Bar, Ticker, User, WatchlistItem
from app.services import bars, breadth, finnhub, fred, market_clock
from app.services import earnings_calendar as calendar_service
from app.services.assets import ensure_ticker, search_tickers
from app.services.quotes import get_quotes
from app.services.symbols import canonical
from app.utils import iso, utcnow

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/market", tags=["market"])

# ---------------------------------------------------------------------------
# Macro data cache (in-process, TTL 5 min)
# ---------------------------------------------------------------------------
_MACRO_CACHE: dict[str, Any] = {}
_MACRO_TTL = 300  # seconds

_MACRO_SYMBOLS: list[tuple[str, str, str]] = [
    ("^VIX",      "VIX",     "Volatility index"),
    ("^TNX",      "10Y",     "10-yr Treasury yield"),
    ("^IRX",      "3M",      "3-month Treasury yield"),
    ("^TYX",      "30Y",     "30-yr Treasury yield"),
    ("DX-Y.NYB",  "DXY",     "US Dollar index"),
    ("GC=F",      "Gold",    "Gold ($/oz)"),
    ("CL=F",      "WTI",     "WTI Crude Oil ($/bbl)"),
    ("BTC-USD",   "BTC",     "Bitcoin"),
]


def _fetch_macro_sync() -> list[dict[str, Any]]:
    import yfinance as yf  # noqa: PLC0415

    tickers = yf.Tickers(" ".join(sym for sym, _, _ in _MACRO_SYMBOLS))
    items = []
    for yf_sym, label, description in _MACRO_SYMBOLS:
        try:
            ticker = tickers.tickers[yf_sym]
            info = ticker.fast_info
            price = float(getattr(info, "last_price", None) or 0)
            prev  = float(getattr(info, "previous_close", None) or price)
            change_pct = ((price - prev) / prev * 100) if prev else 0.0
            items.append({
                "symbol":      yf_sym,
                "label":       label,
                "description": description,
                "price":       round(price, 4),
                "change_pct":  round(change_pct, 3),
            })
        except Exception as exc:  # pragma: no cover
            log.debug("macro fetch failed for %s: %s", yf_sym, exc)
    return items


async def _get_macro() -> list[dict[str, Any]]:
    now = time.time()
    if _MACRO_CACHE.get("ts", 0) + _MACRO_TTL > now:
        return _MACRO_CACHE["data"]  # type: ignore[return-value]
    data = await asyncio.to_thread(_fetch_macro_sync)
    _MACRO_CACHE["data"] = data
    _MACRO_CACHE["ts"] = now
    return data


@router.get("/status")
async def market_status() -> dict:
    state = await market_clock.get_market_state()
    return {
        **state,
        "data_sources": {
            "alpaca": bool(settings.alpaca_api_key_id),
            "finnhub": bool(settings.finnhub_api_key),
            "yfinance": True,
            "feed": settings.alpaca_feed,
        },
    }


@router.get("/overview")
async def market_overview(
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_optional_user),
) -> dict:
    symbols = settings.index_symbol_list
    quotes = await get_quotes(session, symbols)
    indices = []
    for symbol in symbols:
        quote = quotes.get(symbol)
        frame = await bars.load_daily_frame(session, symbol, years=1)
        sparkline = (
            [round(float(x), 2) for x in frame["close"].tail(40).tolist()]
            if not frame.empty
            else []
        )
        indices.append(
            {
                "symbol": symbol,
                "quote": quote,
                "sparkline": sparkline,
                "name": {
                    "SPY": "S&P 500",
                    "QQQ": "Nasdaq 100",
                    "DIA": "Dow Jones",
                    "IWM": "Russell 2000",
                }.get(symbol, symbol),
            }
        )

    breadth_symbols = settings.fast_universe_list
    if user is not None:
        rows = list(
            (
                await session.execute(
                    select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)
                )
            ).scalars()
        )
        if rows:
            breadth_symbols = list(dict.fromkeys(list(rows) + breadth_symbols))
    breadth_quotes = await get_quotes(session, breadth_symbols[:20])
    advances = sum(1 for q in breadth_quotes.values() if (q.get("change_pct") or 0) > 0)
    declines = sum(1 for q in breadth_quotes.values() if (q.get("change_pct") or 0) < 0)

    return {
        "market": await market_clock.get_market_state(),
        "indices": indices,
        "breadth": {
            "advances": advances,
            "declines": declines,
            "universe": len(breadth_quotes),
        },
        "as_of": iso(None) or "",
    }


@router.get("/movers")
async def movers(
    symbols: str = Query(default=""),
    limit: int = Query(default=8, ge=1, le=30),
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_optional_user),
) -> dict:
    if symbols:
        symbols_list = [canonical(s) for s in symbols.split(",") if s.strip()]
    elif user is not None:
        symbols_list = list(
            (
                await session.execute(
                    select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)
                )
            ).scalars()
        )
    else:
        symbols_list = settings.fast_universe_list
    if not symbols_list:
        symbols_list = settings.fast_universe_list
    quotes = await get_quotes(session, symbols_list[:25])
    ranked = sorted(
        [q for q in quotes.values() if q.get("price")],
        key=lambda q: q.get("change_pct") or 0,
        reverse=True,
    )
    return {
        "gainers": ranked[:limit],
        "losers": list(reversed(ranked[-limit:])) if ranked else [],
        "universe": len(ranked),
    }


@router.get("/search")
async def search(
    q: str = Query(default="", max_length=60),
    limit: int = Query(default=15, ge=1, le=30),
    session: AsyncSession = Depends(get_session),
) -> dict:
    results = await search_tickers(session, q, limit=limit)
    if len(results) < 5 and len(q.strip()) >= 1:
        remote = await finnhub.search_symbols(q)
        existing = {r["symbol"] for r in results}
        for item in remote:
            symbol = canonical(item["symbol"])
            if symbol in existing:
                continue
            await ensure_ticker(session, symbol)
            ticker = await session.get(Ticker, symbol)
            if ticker and not ticker.name:
                ticker.name = item.get("name") or symbol
                session.add(ticker)
            results.append(
                {"symbol": symbol, "name": item.get("name") or symbol, "exchange": "US"}
            )
            existing.add(symbol)
            if len(results) >= limit:
                break
        await session.commit()
    return {"results": results[:limit], "query": q}


@router.get("/universe")
async def universe(
    q: str = Query(default="", max_length=40),
    limit: int = Query(default=100, ge=10, le=250),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbols = settings.market_universe_list
    if q.strip():
        needle = q.strip().lower()
        symbols = [s for s in symbols if needle in s.lower()]
    symbols = symbols[:limit]
    quotes = await get_quotes(session, symbols)
    tickers = {
        t.symbol: t
        for t in (
            await session.execute(select(Ticker).where(Ticker.symbol.in_(symbols)))
        ).scalars()
    }
    cutoff = utcnow() - timedelta(days=70)
    spark_rows = (
        await session.execute(
            select(Bar.symbol, Bar.ts, Bar.close)
            .where(
                Bar.symbol.in_(symbols),
                Bar.timeframe == "1d",
                Bar.ts >= cutoff,
            )
            .order_by(Bar.symbol, Bar.ts)
        )
    ).all()
    sparklines: dict[str, list[float]] = {}
    for bar_symbol, _ts, close in spark_rows:
        sparklines.setdefault(bar_symbol, []).append(round(float(close), 2))

    items = []
    for symbol in symbols:
        ticker = tickers.get(symbol)
        items.append(
            {
                "symbol": symbol,
                "name": ticker.name if ticker else symbol,
                "sector": ticker.sector if ticker else "",
                "exchange": ticker.exchange if ticker else "",
                "quote": quotes.get(symbol),
                "sparkline": sparklines.get(symbol, [])[-30:],
            }
        )
    return {"items": items, "count": len(items)}


@router.get("/macro")
async def macro_data() -> dict:
    """Live macro indicators: VIX, Treasury yields, DXY, Gold, Oil, BTC."""
    items = await _get_macro()
    return {"items": items, "as_of": iso(utcnow())}


@router.get("/macro/history")
async def macro_history(
    series: str = Query(default="", description="comma-separated FRED ids; default all"),
    days: int = Query(default=730, ge=30, le=3650),
    session: AsyncSession = Depends(get_session),
) -> dict:
    ids = [s.strip().upper() for s in series.split(",") if s.strip()] or None
    return await fred.macro_history(session, ids, days)


@router.get("/macro/releases")
async def macro_releases(days: int = Query(default=45, ge=1, le=120)) -> dict:
    return await fred.release_calendar(days)


@router.get("/breadth")
async def market_breadth(session: AsyncSession = Depends(get_session)) -> dict:
    return await breadth.market_breadth(session)


@router.get("/sectors")
async def sector_performance() -> dict:
    return await breadth.sector_performance()


@router.get("/news")
async def market_news(limit: int = Query(default=20, ge=1, le=50)) -> dict:
    items = await finnhub.market_news("general", limit=limit)
    return {"items": items}


@router.get("/calendar")
async def earnings_calendar(
    watchlist_only: bool = Query(default=False),
    user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Upcoming earnings events (next 60 days) for the market universe or user's watchlist."""
    symbols: list[str]
    if watchlist_only and user is not None:
        symbols = list(
            (
                await session.execute(
                    select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)
                )
            ).scalars()
        )
        if not symbols:
            symbols = settings.market_universe_list[:20]
    else:
        symbols = settings.market_universe_list

    rows = (await session.execute(select(Ticker.symbol, Ticker.name).where(Ticker.symbol.in_(symbols)))).all()
    names = {sym: name for sym, name in rows if name and name != sym}
    return await calendar_service.get_earnings_calendar(symbols, names)
