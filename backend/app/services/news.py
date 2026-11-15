from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsItem, NewsRead, NewsSymbolMap
from app.services import finnhub, gdelt, sec_edgar, yfinance_client
from app.services.market_clock import news_available_at
from app.services.symbols import canonical, finnhub_symbol, yahoo_symbol
from app.utils import iso

log = logging.getLogger(__name__)


def _hash(*parts: str) -> str:
    return hashlib.sha1("|".join([p or "" for p in parts]).encode("utf-8")).hexdigest()


def _from_finnhub(item: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    headline = (item.get("headline") or "").strip()
    if not headline:
        return None
    published = datetime.utcfromtimestamp(int(item.get("datetime") or 0)) if item.get("datetime") else datetime.utcnow()
    url = item.get("url") or ""
    return {
        "id": str(item.get("id") or _hash(url, headline)),
        "headline": headline,
        "summary": (item.get("summary") or "").strip(),
        "url": url,
        "image_url": item.get("image") or "",
        "source": item.get("source") or "",
        "published_at": published,
        "available_at": news_available_at(published),
        "raw_json": item,
        "symbols": [symbol],
    }


def _from_yahoo(item: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    content = item.get("content") if isinstance(item.get("content"), dict) else item
    headline = (content.get("title") or content.get("headline") or "").strip()
    if not headline:
        return None
    pub = content.get("pubDate") or content.get("displayTime")
    published = datetime.utcnow()
    if pub:
        try:
            published = datetime.fromisoformat(str(pub).replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            pass
    provider = content.get("provider") or {}
    canonical_url = content.get("canonicalUrl") or {}
    thumbnail = content.get("thumbnail") or {}
    resolutions = thumbnail.get("resolutions") or []
    image = resolutions[0].get("url") if resolutions else ""
    url = canonical_url.get("url") or content.get("link") or ""
    return {
        "id": str(content.get("id") or _hash(url, headline)),
        "headline": headline,
        "summary": (content.get("summary") or content.get("description") or "").strip(),
        "url": url,
        "image_url": image,
        "source": provider.get("displayName") or "Yahoo Finance",
        "published_at": published,
        "available_at": news_available_at(published),
        "raw_json": content,
        "symbols": [symbol],
    }


async def ingest_symbol(session: AsyncSession, symbol: str, days: int = 7, limit: int = 30) -> int:
    symbol = canonical(symbol)
    items = await finnhub.company_news(finnhub_symbol(symbol), days=days)
    normalized = [_from_finnhub(i, symbol) for i in items[:limit]]
    if not any(normalized):
        remote = await yfinance_client.fetch_news(yahoo_symbol(symbol))
        normalized = [_from_yahoo(i, symbol) for i in remote[:limit]]
    return await _store_normalized(session, normalized)


async def _store_normalized(session: AsyncSession, normalized: list[dict[str, Any] | None]) -> int:
    normalized = [item for item in normalized if item]
    if not normalized:
        return 0
    for item in normalized:
        if item.get("available_at") is None and item.get("published_at") is not None:
            item["available_at"] = news_available_at(item["published_at"])
    ids = [item["id"] for item in normalized]
    existing = set(
        (
            await session.execute(select(NewsItem.id).where(NewsItem.id.in_(ids)))
        ).scalars()
    )
    inserted = 0
    for item in normalized:
        symbols = item.pop("symbols", [])
        if item["id"] not in existing:
            session.add(NewsItem(**item, fetched_at=datetime.utcnow()))
            inserted += 1
        for sym in symbols:
            stmt = sqlite_insert(NewsSymbolMap).values(news_id=item["id"], symbol=sym)
            stmt = stmt.on_conflict_do_nothing()
            await session.execute(stmt)
    await session.commit()
    return inserted


async def ingest_sec_symbol(
    session: AsyncSession,
    symbol: str,
    days: int = 3650,
    limit: int = 500,
) -> int:
    symbol = canonical(symbol)
    since = date.today() - timedelta(days=days)
    rows = await sec_edgar.fetch_8k_filings(symbol, since, limit=limit)
    return await _store_normalized(session, rows)


async def ingest_sec_for_symbols(
    session: AsyncSession,
    symbols: list[str],
    days: int = 120,
    limit: int = 200,
) -> dict[str, int]:
    result: dict[str, int] = {}
    seen: set[str] = set()
    for symbol in symbols:
        sym = canonical(symbol)
        if sym in seen:
            continue
        seen.add(sym)
        try:
            result[sym] = await ingest_sec_symbol(session, sym, days=days, limit=limit)
        except Exception as exc:  # pragma: no cover
            log.debug("SEC ingest failed for %s: %s", sym, exc)
            result[sym] = 0
    return result


async def backfill_sec(
    session: AsyncSession,
    symbols: list[str],
    years: int = 10,
    limit: int = 500,
) -> dict[str, int]:
    return await ingest_sec_for_symbols(
        session,
        symbols,
        days=max(1, years) * 365,
        limit=limit,
    )


async def ingest_gdelt_day(
    session: AsyncSession,
    day: date,
    symbols: list[str] | None = None,
) -> int:
    items = await gdelt.fetch_day(day, symbols)
    return await _store_normalized(session, items)


async def backfill_gdelt(
    session: AsyncSession,
    symbols: list[str],
    start: date | None = None,
    end: date | None = None,
    years: int = 10,
    concurrency: int = 4,
) -> dict[str, Any]:
    symbols = sorted({canonical(symbol) for symbol in symbols})
    today = date.today()
    end = min(end or today - timedelta(days=1), today - timedelta(days=1))
    start = max(gdelt.GDELT_START, start or end - timedelta(days=max(1, years) * 365))
    if start > end:
        return {"days": 0, "inserted": 0, "items": 0, "start": start.isoformat(), "end": end.isoformat()}

    key = ",".join(sorted(symbols)) or "ALL"
    state = gdelt.load_state()
    completed = set(state.get(key, []))
    pending = [day for day in gdelt.iter_days(start, end) if day.isoformat() not in completed]
    if not pending:
        return {
            "days": 0,
            "inserted": 0,
            "items": 0,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }

    inserted = 0
    items_seen = 0
    concurrency = max(1, min(concurrency, 8))
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(
        timeout=90.0,
        follow_redirects=True,
        limits=httpx.Limits(max_connections=concurrency + 2, max_keepalive_connections=concurrency),
    ) as client:
        for offset in range(0, len(pending), concurrency * 2):
            batch = pending[offset : offset + concurrency * 2]

            async def fetch(day: date):
                async with semaphore:
                    return day, await gdelt.fetch_day(day, symbols, client)

            results = await asyncio.gather(*(fetch(day) for day in batch), return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    log.warning("GDELT day failed: %s", result)
                    continue
                day, items = result
                items_seen += len(items)
                inserted += await _store_normalized(session, items)
                completed.add(day.isoformat())
            state[key] = sorted(completed)
            gdelt.save_state(state)
            log.info(
                "GDELT backfill %s..%s: %s/%s days, %s items",
                start,
                end,
                len(completed),
                len(pending),
                items_seen,
            )
    return {
        "days": len(pending),
        "inserted": inserted,
        "items": items_seen,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


async def ingest_for_symbols(session: AsyncSession, symbols: list[str], days: int = 7) -> dict[str, int]:
    result: dict[str, int] = {}
    seen: set[str] = set()
    for symbol in symbols:
        sym = canonical(symbol)
        if sym in seen:
            continue
        seen.add(sym)
        try:
            result[sym] = await ingest_symbol(session, sym, days=days)
        except Exception as exc:  # pragma: no cover
            log.debug("News ingest failed for %s: %s", sym, exc)
            result[sym] = 0
    return result


async def _symbols_for_news(session: AsyncSession, news_ids: list[str]) -> dict[str, list[str]]:
    if not news_ids:
        return {}
    rows = await session.execute(
        select(NewsSymbolMap.news_id, NewsSymbolMap.symbol).where(NewsSymbolMap.news_id.in_(news_ids))
    )
    out: dict[str, list[str]] = {}
    for news_id, symbol in rows.all():
        out.setdefault(news_id, []).append(symbol)
    return out


def serialize_news(item: NewsItem, symbols: list[str], read: bool = False) -> dict[str, Any]:
    return {
        "id": item.id,
        "headline": item.headline,
        "summary": item.summary,
        "url": item.url,
        "image_url": item.image_url,
        "source": item.source,
        "published_at": iso(item.published_at),
        "available_at": iso(item.available_at),
        "sentiment": item.sentiment,
        "sentiment_label": item.sentiment_label,
        "sentiment_pos": item.sentiment_pos,
        "sentiment_neg": item.sentiment_neg,
        "sentiment_neu": item.sentiment_neu,
        "novelty": item.novelty,
        "event_type": item.event_type,
        "importance": item.importance,
        "symbols": symbols,
        "read": read,
    }


async def list_news(
    session: AsyncSession,
    user_id: int | None = None,
    symbols: list[str] | None = None,
    limit: int = 30,
    offset: int = 0,
    sentiment: str | None = None,
    event: str | None = None,
    unread_only: bool = False,
    days: int | None = None,
) -> dict[str, Any]:
    # Avoid JOIN+DISTINCT: use EXISTS so the partial index on published_at drives the scan
    query = select(NewsItem).where(~NewsItem.id.like("gdelt-%"))
    if symbols:
        sym_list = [canonical(s) for s in symbols]
        exists_sub = (
            select(NewsSymbolMap.news_id)
            .where(
                NewsSymbolMap.news_id == NewsItem.id,
                NewsSymbolMap.symbol.in_(sym_list),
            )
            .correlate(NewsItem)
            .exists()
        )
        query = query.where(exists_sub)
    if sentiment in ("positive", "negative", "neutral"):
        query = query.where(NewsItem.sentiment_label == sentiment)
    if event:
        query = query.where(NewsItem.event_type == event)
    if days:
        query = query.where(NewsItem.published_at >= datetime.utcnow() - timedelta(days=days))
    query = query.order_by(NewsItem.published_at.desc()).offset(offset).limit(limit + 1)
    rows = list((await session.execute(query)).scalars())
    has_more = len(rows) > limit
    rows = rows[:limit]
    ids = [row.id for row in rows]
    symbols_map = await _symbols_for_news(session, ids)

    reads: set[str] = set()
    if user_id is not None and ids:
        reads = set(
            (
                await session.execute(
                    select(NewsRead.news_id).where(
                        NewsRead.user_id == user_id, NewsRead.news_id.in_(ids)
                    )
                )
            ).scalars()
        )
    items = [serialize_news(row, symbols_map.get(row.id, []), row.id in reads) for row in rows]
    if unread_only:
        items = [item for item in items if not item["read"]]
    return {"items": items, "has_more": has_more, "offset": offset + len(rows)}


async def mark_read(session: AsyncSession, user_id: int, news_ids: list[str]) -> int:
    if not news_ids:
        return 0
    for news_id in news_ids:
        stmt = sqlite_insert(NewsRead).values(user_id=user_id, news_id=news_id, read_at=datetime.utcnow())
        stmt = stmt.on_conflict_do_nothing()
        await session.execute(stmt)
    await session.commit()
    return len(news_ids)


async def mark_all_read(session: AsyncSession, user_id: int, symbols: list[str] | None = None) -> int:
    query = select(NewsItem.id).where(~NewsItem.id.like("gdelt-%"))
    if symbols:
        query = query.join(NewsSymbolMap, NewsSymbolMap.news_id == NewsItem.id).where(
            NewsSymbolMap.symbol.in_([canonical(s) for s in symbols])
        )
    ids = list((await session.execute(query.limit(500))).scalars())
    return await mark_read(session, user_id, ids)


async def unread_count(session: AsyncSession, user_id: int, symbols: list[str] | None = None) -> int:
    query = (
        select(func.count(NewsItem.id))
        .select_from(NewsItem)
        .where(~NewsItem.id.like("gdelt-%"))
    )
    if symbols:
        sym_list = [canonical(s) for s in symbols]
        exists_sub = (
            select(NewsSymbolMap.news_id)
            .where(
                NewsSymbolMap.news_id == NewsItem.id,
                NewsSymbolMap.symbol.in_(sym_list),
            )
            .correlate(NewsItem)
            .exists()
        )
        query = query.where(exists_sub)
    query = query.outerjoin(
        NewsRead,
        (NewsRead.news_id == NewsItem.id) & (NewsRead.user_id == user_id),
    ).where(NewsRead.news_id.is_(None))
    return int((await session.execute(query)).scalar_one())


async def latest_for_symbols(session: AsyncSession, symbols: list[str], limit: int = 12, days: int = 14) -> list[dict[str, Any]]:
    result = await list_news(
        session=session,
        symbols=symbols,
        limit=limit,
        days=days,
    )
    return result["items"]
