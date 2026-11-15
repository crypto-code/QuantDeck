from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, get_session
from app.deps import get_current_user
from app.models import Bar, Ticker, User, WatchlistItem
from app.schemas import WatchlistAdd, WatchlistUpdate
from app.services import bars, yfinance_client
from app.services.assets import ensure_ticker, update_ticker_profile
from app.services.onboarding import start_onboarding
from app.services.quotes import get_quotes
from app.services.symbols import canonical, is_valid_symbol
from app.utils import iso, utcnow

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


async def _warm(symbol: str) -> None:
    try:
        async with SessionLocal() as session:
            await bars.ensure_daily_bars(session, symbol, years=20)
            info = await yfinance_client.fetch_info(symbol)
            if info.get("name"):
                await update_ticker_profile(session, symbol, info)
    except Exception as exc:  # pragma: no cover
        log.debug("Warm failed for %s: %s", symbol, exc)


async def _serialize(session: AsyncSession, rows: list[WatchlistItem]) -> list[dict]:
    if not rows:
        return []
    symbols = [r.symbol for r in rows]
    tickers = {
        t.symbol: t
        for t in (
            await session.execute(select(Ticker).where(Ticker.symbol.in_(symbols)))
        ).scalars()
    }
    quotes = await get_quotes(session, symbols)
    cutoff = utcnow() - timedelta(days=70)
    spark_rows = (
        await session.execute(
            select(Bar.symbol, Bar.ts, Bar.close).where(
                Bar.symbol.in_(symbols),
                Bar.timeframe == "1d",
                Bar.ts >= cutoff,
            ).order_by(Bar.symbol, Bar.ts)
        )
    ).all()
    sparklines: dict[str, list[float]] = {}
    for bar_symbol, _ts, close in spark_rows:
        sparklines.setdefault(bar_symbol, []).append(round(float(close), 2))
    out = []
    for row in rows:
        ticker = tickers.get(row.symbol)
        out.append(
            {
                "symbol": row.symbol,
                "name": ticker.name if ticker else row.symbol,
                "sector": ticker.sector if ticker else "",
                "exchange": ticker.exchange if ticker else "",
                "is_favorite": row.is_favorite,
                "sort_order": row.sort_order,
                "note": row.note,
                "added_at": iso(row.added_at),
                "quote": quotes.get(row.symbol),
                "sparkline": sparklines.get(row.symbol, [])[-30:],
            }
        )
    return out


@router.get("")
async def list_watchlist(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = list(
        (
            await session.execute(
                select(WatchlistItem)
                .where(WatchlistItem.user_id == user.id)
                .order_by(WatchlistItem.sort_order, WatchlistItem.id)
            )
        ).scalars()
    )
    items = await _serialize(session, rows)
    return {"items": items, "count": len(items)}


@router.post("", status_code=201)
async def add_watchlist(
    payload: WatchlistAdd,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(payload.symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid ticker symbol")

    count = (
        await session.execute(
            select(func.count()).select_from(WatchlistItem).where(WatchlistItem.user_id == user.id)
        )
    ).scalar_one()
    if count >= 50:
        raise HTTPException(status_code=400, detail="Watchlist limit reached (50)")

    existing = (
        await session.execute(
            select(WatchlistItem).where(
                WatchlistItem.user_id == user.id, WatchlistItem.symbol == symbol
            )
        )
    ).scalar_one_or_none()
    if existing:
        return {"symbol": symbol, "already_exists": True}

    await ensure_ticker(session, symbol)
    max_order = (
        await session.execute(
            select(func.max(WatchlistItem.sort_order)).where(WatchlistItem.user_id == user.id)
        )
    ).scalar_one() or 0
    item = WatchlistItem(
        user_id=user.id,
        symbol=symbol,
        is_favorite=payload.is_favorite,
        note=payload.note,
        sort_order=payload.sort_order if payload.sort_order is not None else max_order + 1,
        added_at=utcnow(),
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    start_onboarding(symbol)
    return {"symbol": symbol, "item": await _serialize(session, [item])}


@router.patch("/{symbol}")
async def update_watchlist(
    symbol: str,
    payload: WatchlistUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    item = (
        await session.execute(
            select(WatchlistItem).where(
                WatchlistItem.user_id == user.id, WatchlistItem.symbol == symbol
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not in watchlist")
    if payload.is_favorite is not None:
        item.is_favorite = payload.is_favorite
    if payload.note is not None:
        item.note = payload.note
    if payload.sort_order is not None:
        item.sort_order = payload.sort_order
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return {"item": (await _serialize(session, [item]))[0]}


@router.delete("/{symbol}")
async def remove_watchlist(
    symbol: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    item = (
        await session.execute(
            select(WatchlistItem).where(
                WatchlistItem.user_id == user.id, WatchlistItem.symbol == symbol
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not in watchlist")
    await session.delete(item)
    await session.commit()
    return {"ok": True, "symbol": symbol}


@router.post("/reorder")
async def reorder(
    order: list[str],
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = list(
        (
            await session.execute(
                select(WatchlistItem).where(WatchlistItem.user_id == user.id)
            )
        ).scalars()
    )
    index = {canonical(s): i for i, s in enumerate(order)}
    for row in rows:
        row.sort_order = index.get(row.symbol, row.sort_order + 1000)
        session.add(row)
    await session.commit()
    return {"ok": True}
