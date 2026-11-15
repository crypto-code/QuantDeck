from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, get_session
from app.deps import get_current_user, get_optional_user
from app.models import User, WatchlistItem
from app.services import alerts_service
from app.services import news as news_service
from app.services import signals
from app.services.symbols import canonical

router = APIRouter(prefix="/api/news", tags=["news"])


async def _default_symbols(session: AsyncSession, user: User | None) -> list[str]:
    if user is None:
        return []
    return list(
        (
            await session.execute(
                select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)
            )
        ).scalars()
    )


@router.get("")
async def list_news(
    symbols: str = Query(default=""),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    sentiment: str | None = None,
    event: str | None = None,
    unread: bool = False,
    days: int | None = Query(default=None, ge=1, le=365),
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_optional_user),
) -> dict:
    symbol_list = [canonical(s) for s in symbols.split(",") if s.strip()]
    if not symbol_list:
        symbol_list = await _default_symbols(session, user)
    return await news_service.list_news(
        session,
        user_id=user.id if user else None,
        symbols=symbol_list,
        limit=limit,
        offset=offset,
        sentiment=sentiment,
        event=event,
        unread_only=unread,
        days=days,
    )


@router.get("/unread-count")
async def unread_count(
    symbols: str = Query(default=""),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    symbol_list = [canonical(s) for s in symbols.split(",") if s.strip()]
    if not symbol_list:
        symbol_list = await _default_symbols(session, user)
    count = await news_service.unread_count(session, user.id, symbol_list)
    return {"unread": count}


@router.post("/{news_id}/read")
async def mark_read(
    news_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    await news_service.mark_read(session, user.id, [news_id])
    return {"ok": True}


@router.post("/read-all")
async def mark_all_read(
    symbols: str = Query(default=""),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    symbol_list = [canonical(s) for s in symbols.split(",") if s.strip()]
    if not symbol_list:
        symbol_list = await _default_symbols(session, user)
    count = await news_service.mark_all_read(session, user.id, symbol_list)
    return {"ok": True, "marked": count}


@router.post("/refresh")
async def refresh_news(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    symbols = await _default_symbols(session, user)
    if not symbols:
        raise HTTPException(status_code=400, detail="Add tickers to your watchlist first")
    inserted = await news_service.ingest_for_symbols(session, symbols[:20], days=7)
    scored = await signals.score_pending(session, limit=80)
    alerts = await alerts_service.generate_alerts(session, hours=24)
    return {
        "ingested": sum(inserted.values()),
        "by_symbol": inserted,
        "scored_symbols": scored,
        "alerts": alerts,
    }


@router.post("/ingest")
async def ingest_symbols(
    symbols: str = Query(...),
    days: int = Query(default=7, ge=1, le=30),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    symbol_list = [canonical(s) for s in symbols.split(",") if s.strip()][:20]
    inserted = await news_service.ingest_for_symbols(session, symbol_list, days=days)
    scored = await signals.score_pending(session, limit=100)
    asyncio.create_task(_noop())
    return {"ingested": sum(inserted.values()), "by_symbol": inserted, "scored_symbols": scored}


async def _noop() -> None:
    return None
