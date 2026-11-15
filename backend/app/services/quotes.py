from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QuoteCache
from app.services import alpaca, bars, finnhub, market_clock
from app.services.quote_hub import hub
from app.services.symbols import alpaca_symbol, canonical, yahoo_symbol
from app.utils import iso, utcnow

log = logging.getLogger(__name__)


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


async def _persist(session: AsyncSession, quote: dict[str, Any]) -> None:
    try:
        payload = {
            "symbol": canonical(quote["symbol"]),
            "price": quote.get("price") or 0,
            "change": quote.get("change") or 0,
            "change_pct": quote.get("change_pct") or 0,
            "prev_close": quote.get("prev_close") or 0,
            "open": quote.get("open") or 0,
            "high": quote.get("high") or 0,
            "low": quote.get("low") or 0,
            "volume": quote.get("volume") or 0,
            "ts": utcnow(),
            "source": quote.get("source") or "finnhub",
        }
        stmt = sqlite_insert(QuoteCache).values(payload)
        stmt = stmt.on_conflict_do_update(
            index_elements=[QuoteCache.symbol],
            set_={k: getattr(stmt.excluded, k) for k in payload if k != "symbol"},
        )
        await session.execute(stmt)
        await session.commit()
    except Exception as exc:  # pragma: no cover
        log.debug("Persist quote failed: %s", exc)


async def _from_alpaca(symbol: str) -> dict[str, Any] | None:
    snap = await alpaca.get_snapshot([alpaca_symbol(symbol)])
    data = snap.get(alpaca_symbol(symbol)) or snap.get(symbol)
    if not data:
        return None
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


async def get_quote(session: AsyncSession, symbol: str) -> dict[str, Any] | None:
    symbol = canonical(symbol)
    state = await market_clock.get_market_state()
    fresh_for = _freshness_seconds(state)

    cached = await hub.get_cached(symbol)
    if cached and time.time() - float(cached.get("ts") or 0) < fresh_for:
        return cached

    row = await session.get(QuoteCache, symbol)
    if row is not None:
        quote = _row_to_quote(row)
        if time.time() - float(quote.get("ts") or 0) < fresh_for:
            hub.quotes[symbol] = quote
            return quote

    quote = await finnhub.quote(symbol)
    if quote:
        hub.quotes[symbol] = quote
        await _persist(session, quote)
        return quote

    quote = await _from_alpaca(symbol)
    if quote:
        hub.quotes[symbol] = quote
        await _persist(session, quote)
        return quote

    if row is not None:
        return _row_to_quote(row)

    frame = await bars.load_daily_frame(session, symbol, years=1)
    if not frame.empty:
        last = frame.iloc[-1]
        prev = frame.iloc[-2] if len(frame) > 1 else last
        change = float(last["close"]) - float(prev["close"])
        return {
            "symbol": symbol,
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


async def get_quotes(session: AsyncSession, symbols: list[str]) -> dict[str, dict[str, Any]]:
    unique = []
    seen = set()
    for symbol in symbols:
        sym = canonical(symbol)
        if sym and sym not in seen:
            seen.add(sym)
            unique.append(sym)
    results = await asyncio.gather(
        *[get_quote(session, symbol) for symbol in unique], return_exceptions=True
    )
    out: dict[str, dict[str, Any]] = {}
    for symbol, result in zip(unique, results):
        if isinstance(result, dict):
            out[symbol] = result
    return out


async def snapshot_payload(session: AsyncSession, symbols: list[str]) -> list[dict[str, Any]]:
    quotes = await get_quotes(session, symbols)
    return [quotes[s] for s in quotes]
