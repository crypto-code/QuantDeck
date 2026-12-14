from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QuoteCache
from app.services import alpaca, bars, finnhub, market_clock
from app.services.quote_hub import hub
from app.services.symbols import alpaca_symbol, canonical, yahoo_symbol
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

_refresh_lock = asyncio.Lock()


def _freshness_seconds(state: dict[str, Any]) -> int:
    if state.get("is_open"):
        return 30
    if state.get("status") in ("pre", "after"):
        return 60
    return 900


def _row_to_quote(row: QuoteCache) -> dict[str, Any]:
    return {
        "symbol": row.symbol,
        "price": row.price,
        "change": row.change,
        "change_pct": row.change_pct,
        "prev_close": row.prev_close,
        "open": row.open,
        "high": row.high,
        "low": row.low,
        "volume": row.volume,
        "ts": row.ts.replace(tzinfo=None).timestamp() if row.ts else time.time(),
        "source": row.source,
        "as_of": iso(row.ts),
    }


def _snapshot_to_quote(symbol: str, data: dict[str, Any]) -> dict[str, Any] | None:
    trade = data.get("latestTrade") or {}
    daily = data.get("dailyBar") or {}
    prev = data.get("prevDailyBar") or {}
    price = float(trade.get("p") or daily.get("c") or 0)
    prev_close = float(prev.get("c") or 0)
    if price <= 0:
        return None
    change = price - prev_close if prev_close else 0.0
    return {
        "symbol": canonical(symbol),
        "price": round(price, 4),
        "change": round(change, 4),
        "change_pct": round(change / prev_close * 100, 4) if prev_close else 0.0,
        "prev_close": prev_close,
        "open": float(daily.get("o") or 0),
        "high": float(daily.get("h") or 0),
        "low": float(daily.get("l") or 0),
        "volume": float(daily.get("v") or 0),
        "ts": time.time(),
        "source": "alpaca-iex",
    }


async def _persist_many(session: AsyncSession, quotes: list[dict[str, Any]]) -> None:
    if not quotes:
        return
    for q in quotes:
        try:
            payload = {
                "symbol": canonical(q["symbol"]),
                "price": q.get("price") or 0,
                "change": q.get("change") or 0,
                "change_pct": q.get("change_pct") or 0,
                "prev_close": q.get("prev_close") or 0,
                "open": q.get("open") or 0,
                "high": q.get("high") or 0,
                "low": q.get("low") or 0,
                "volume": q.get("volume") or 0,
                "ts": utcnow(),
                "source": q.get("source") or "alpaca-iex",
            }
            stmt = sqlite_insert(QuoteCache).values(payload)
            stmt = stmt.on_conflict_do_update(
                index_elements=[QuoteCache.symbol],
                set_={k: getattr(stmt.excluded, k) for k in payload if k != "symbol"},
            )
            await session.execute(stmt)
        except Exception as exc:
            log.debug("Persist quote failed for %s: %s", q.get("symbol"), exc)
    try:
        await session.commit()
    except Exception as exc:
        log.debug("Batch quote commit failed: %s", exc)


async def get_quotes(session: AsyncSession, symbols: list[str]) -> dict[str, dict[str, Any]]:
    unique: list[str] = []
    seen: set[str] = set()
    for s in symbols:
        sym = canonical(s) if s else ""
        if sym and sym not in seen:
            seen.add(sym)
            unique.append(sym)
    if not unique:
        return {}

    state = await market_clock.get_market_state()
    fresh_for = _freshness_seconds(state)
    now = time.time()

    result: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    for sym in unique:
        cached = await hub.get_cached(sym)
        if cached and now - float(cached.get("ts") or 0) < fresh_for:
            result[sym] = cached
        else:
            missing.append(sym)

    if not missing:
        return result

    async with _refresh_lock:
        # Re-check hub under lock - a concurrent caller may have fetched already
        still_missing: list[str] = []
        for sym in missing:
            cached = await hub.get_cached(sym)
            if cached and now - float(cached.get("ts") or 0) < fresh_for:
                result[sym] = cached
            else:
                still_missing.append(sym)

        if not still_missing:
            return result

        # Batch DB read
        db_rows = (
            await session.execute(
                select(QuoteCache).where(QuoteCache.symbol.in_(still_missing))
            )
        ).scalars().all()
        db_quotes: dict[str, dict[str, Any]] = {row.symbol: _row_to_quote(row) for row in db_rows}

        to_fetch: list[str] = []
        for sym in still_missing:
            dq = db_quotes.get(sym)
            if dq and time.time() - float(dq.get("ts") or 0) < fresh_for:
                result[sym] = dq
                hub.quotes[sym] = dq
            else:
                to_fetch.append(sym)

        if to_fetch:
            # Single Alpaca batch snapshot
            snap = await alpaca.get_snapshot(to_fetch)
            fetched: dict[str, dict[str, Any]] = {}
            for sym in to_fetch:
                data = snap.get(sym) or snap.get(alpaca_symbol(sym))
                if data:
                    q = _snapshot_to_quote(sym, data)
                    if q:
                        fetched[sym] = q

            # Finnhub fallback for symbols not in snapshot
            for sym in to_fetch:
                if sym not in fetched:
                    q = await finnhub.quote(sym)
                    if q:
                        fetched[sym] = {**q, "symbol": canonical(sym)}

            # Persist batch and update hub
            if fetched:
                await _persist_many(session, list(fetched.values()))
                for sym, q in fetched.items():
                    hub.quotes[sym] = q
                    result[sym] = q

            # Stale DB fallback for anything still missing
            for sym in to_fetch:
                if sym not in result and sym in db_quotes:
                    result[sym] = db_quotes[sym]

    return result


async def get_quote(session: AsyncSession, symbol: str) -> dict[str, Any] | None:
    sym = canonical(symbol)
    result = await get_quotes(session, [sym])
    if sym in result:
        return result[sym]

    # Last-resort: synthetic quote from daily bar history
    frame = await bars.load_daily_frame(session, sym, years=1)
    if not frame.empty:
        last = frame.iloc[-1]
        prev = frame.iloc[-2] if len(frame) > 1 else last
        change = float(last["close"]) - float(prev["close"])
        return {
            "symbol": sym,
            "price": float(last["close"]),
            "change": change,
            "change_pct": change / float(prev["close"]) * 100 if prev["close"] else 0,
            "prev_close": float(prev["close"]),
            "open": float(last["open"]),
            "high": float(last["high"]),
            "low": float(last["low"]),
            "volume": float(last["volume"]),
            "ts": time.time(),
            "source": "cached-daily",
        }
    return None


async def snapshot_payload(session: AsyncSession, symbols: list[str]) -> list[dict[str, Any]]:
    quotes = await get_quotes(session, symbols)
    return [quotes[s] for s in quotes]
