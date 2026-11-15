from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from fastapi import WebSocket
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Ticker
from app.services import alpaca
from app.services.symbols import canonical
from app.utils import utcnow

log = logging.getLogger(__name__)

EXCHANGES = {"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS", "NYSE ARCA", "NASDAQ GS", "NASDAQ CM"}


async def seed_assets(session: AsyncSession, force: bool = False) -> int:
    count = (await session.execute(select(func.count()).select_from(Ticker))).scalar_one()
    if count > 500 and not force:
        return 0

    payload: list[dict[str, Any]] = []
    assets = await alpaca.get_assets()
    for asset in assets:
        try:
            if not asset.get("tradable") or asset.get("status") != "active":
                continue
            if asset.get("class") != "us_equity":
                continue
            raw = asset.get("symbol") or ""
            if not raw or "." in raw and raw.split(".")[0] not in {"BRK", "BF"}:
                continue
            exchange = asset.get("exchange") or ""
            if exchange not in EXCHANGES:
                continue
            symbol = canonical(raw)
            if len(symbol) > 6:
                continue
            payload.append(
                {
                    "symbol": symbol,
                    "name": asset.get("name") or "",
                    "exchange": exchange,
                    "asset_class": "us_equity",
                    "updated_at": utcnow(),
                }
            )
        except Exception:
            continue

    if not payload:
        for symbol in settings.market_universe_list + settings.index_symbol_list:
            payload.append(
                {
                    "symbol": canonical(symbol),
                    "name": symbol,
                    "exchange": "NYSE",
                    "asset_class": "us_equity",
                    "updated_at": utcnow(),
                }
            )

    if payload:
        stmt = sqlite_insert(Ticker).values(payload)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Ticker.symbol],
            set_={
                "name": stmt.excluded.name,
                "exchange": stmt.excluded.exchange,
                "asset_class": stmt.excluded.asset_class,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await session.execute(stmt)
        await session.commit()
    log.info("Seeded %s tickers", len(payload))
    return len(payload)


async def ensure_ticker(session: AsyncSession, symbol: str) -> Ticker | None:
    symbol = canonical(symbol)
    ticker = await session.get(Ticker, symbol)
    if ticker is None:
        ticker = Ticker(symbol=symbol, name=symbol, exchange="")
        session.add(ticker)
        await session.commit()
        await session.refresh(ticker)
    return ticker


async def update_ticker_profile(session: AsyncSession, symbol: str, info: dict[str, Any]) -> None:
    symbol = canonical(symbol)
    ticker = await session.get(Ticker, symbol)
    if ticker is None:
        ticker = Ticker(symbol=symbol)
    ticker.name = info.get("name") or ticker.name or symbol
    ticker.sector = info.get("sector") or ticker.sector
    ticker.industry = info.get("industry") or ticker.industry
    ticker.exchange = info.get("exchange") or ticker.exchange
    ticker.updated_at = utcnow()
    session.add(ticker)
    await session.commit()


async def search_tickers(session: AsyncSession, query: str, limit: int = 20) -> list[dict[str, Any]]:
    q = query.strip().upper()
    if not q:
        result = await session.execute(
            select(Ticker).order_by(Ticker.symbol).limit(limit)
        )
        return [{"symbol": t.symbol, "name": t.name, "exchange": t.exchange} for t in result.scalars()]

    starts = await session.execute(
        select(Ticker)
        .where(Ticker.symbol.like(f"{q}%"))
        .order_by(func.length(Ticker.symbol), Ticker.symbol)
        .limit(limit)
    )
    starts_rows = list(starts.scalars())

    contains = await session.execute(
        select(Ticker)
        .where(Ticker.name.ilike(f"%{q}%"))
        .order_by(Ticker.symbol)
        .limit(limit)
    )
    contains_rows = list(contains.scalars())

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in starts_rows + contains_rows:
        if row.symbol in seen:
            continue
        seen.add(row.symbol)
        out.append({"symbol": row.symbol, "name": row.name, "exchange": row.exchange})
        if len(out) >= limit:
            break
    return out
