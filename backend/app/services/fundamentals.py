from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Any

from app.db import SessionLocal

_refresh_tasks: dict[str, asyncio.Task] = {}


def _schedule_refresh(symbol: str) -> None:
    if symbol in _refresh_tasks and not _refresh_tasks[symbol].done():
        return

    async def _do() -> None:
        import app.services.fundamentals as _m
        try:
            async with _m.SessionLocal() as s:
                await _m.get_fundamentals(s, symbol, refresh=True)
        except Exception as exc:
            import logging as _log
            _log.getLogger(__name__).debug("Background fundamentals refresh failed for %s: %s", symbol, exc)
        finally:
            _refresh_tasks.pop(symbol, None)

    task = asyncio.create_task(_do())
    _refresh_tasks[symbol] = task
    task.add_done_callback(lambda _t: _refresh_tasks.pop(symbol, None))

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EarningsEvent, FundamentalSnapshot, Ticker
from app.services import finnhub, sec_edgar, yfinance_client
from app.services import fundamental_schema as schema
from app.services.symbols import (
    canonical,
    finnhub_symbol,
    profile_candidates,
    yahoo_symbol,
)
from app.utils import iso, safe_float, utcnow

log = logging.getLogger(__name__)

FRESH_TTL = timedelta(hours=6)
STALE_AFTER = timedelta(hours=36)
PROVIDER_TIMEOUT = 35.0


def _compact(info: dict[str, Any]) -> dict[str, Any]:
    return schema.derive_metrics(schema.normalize_yahoo_info(info))


def _snapshot_response(
    snapshot: FundamentalSnapshot,
    *,
    stale: bool,
    error: str = "",
    alias: str | None = None,
) -> dict[str, Any]:
    payload = schema.derive_metrics(dict(snapshot.payload_json or {}))
    return {
        "symbol": snapshot.symbol,
        **schema.empty_payload(),
        **payload,
        "earnings": snapshot.earnings_json or [],
        "source": snapshot.source,
        "as_of": iso(snapshot.as_of),
        "stale_after": iso(snapshot.stale_after),
        "updated_at": iso(snapshot.updated_at),
        "stale": stale,
        "error": error or snapshot.error,
        "alias": alias,
    }


def _empty_response(symbol: str, error: str = "") -> dict[str, Any]:
    return {
        "symbol": symbol,
        **schema.empty_payload(),
        "earnings": [],
        "source": "",
        "as_of": None,
        "stale_after": None,
        "updated_at": None,
        "stale": True,
        "error": error,
        "alias": None,
    }


def _fresh(snapshot: FundamentalSnapshot, now) -> bool:
    if snapshot.updated_at is None:
        return False
    return now - snapshot.updated_at <= FRESH_TTL


def _needs_sec(payload: dict[str, Any]) -> bool:
    return not (
        payload.get("revenue_ttm")
        and payload.get("total_equity")
        and payload.get("shares_outstanding")
    )


async def _fetch_yfinance(symbol: str, refresh: bool) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    try:
        info = await asyncio.wait_for(
            yfinance_client.fetch_info(yahoo_symbol(symbol), refresh=refresh),
            timeout=PROVIDER_TIMEOUT,
        )
    except Exception as exc:
        log.info("yfinance fundamentals failed for %s: %s", symbol, exc)
        return {}, [], ""
    payload = schema.derive_metrics(dict(info or {}))
    earnings: list[dict[str, Any]] = []
    try:
        rows = await asyncio.wait_for(
            yfinance_client.fetch_earnings(yahoo_symbol(symbol), refresh=refresh),
            timeout=PROVIDER_TIMEOUT,
        )
        earnings = schema.normalize_earnings(rows)
    except Exception as exc:
        log.debug("yfinance earnings failed for %s: %s", symbol, exc)
    return payload, earnings, "yfinance" if schema.has_fundamental_data(payload) else ""


async def _fetch_finnhub(symbol: str) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    if not finnhub.configured():
        return {}, [], ""
    ticker = finnhub_symbol(symbol)
    try:
        profile = await finnhub.profile(ticker)
        metrics = await finnhub.basic_financials(ticker)
        quote = await finnhub.quote(ticker)
        recommendations = await finnhub.recommendation_trends(ticker)
        earnings_rows = await finnhub.earnings_calendar(ticker)
    except Exception as exc:
        log.info("Finnhub fundamentals failed for %s: %s", symbol, exc)
        return {}, [], ""
    payload = schema.derive_metrics(
        schema.normalize_finnhub(profile, metrics, quote, recommendations)
    )
    earnings = schema.normalize_earnings(earnings_rows)
    return payload, earnings, "finnhub" if schema.has_fundamental_data(payload) else ""


async def _fetch_finnhub_earnings(symbol: str) -> list[dict[str, Any]]:
    if not finnhub.configured():
        return []
    try:
        rows = await finnhub.earnings_calendar(finnhub_symbol(symbol))
    except Exception:
        return []
    return schema.normalize_earnings(rows)


async def _fetch_sec(symbol: str) -> tuple[dict[str, Any], str]:
    try:
        payload = await asyncio.wait_for(
            sec_edgar.fetch_fundamentals(symbol),
            timeout=PROVIDER_TIMEOUT,
        )
    except Exception as exc:
        log.info("SEC fundamentals failed for %s: %s", symbol, exc)
        return {}, ""
    if not payload:
        return {}, ""
    return schema.derive_metrics(payload), "sec-edgar"


async def _fetch_live(
    session: AsyncSession,
    symbol: str,
    refresh: bool,
) -> tuple[
    dict[str, Any],
    list[dict[str, Any]],
    list[str],
    list[str],
    str | None,
]:
    payload: dict[str, Any] = {}
    earnings: list[dict[str, Any]] = []
    sources: list[str] = []
    errors: list[str] = []
    alias: str | None = None
    primary = canonical(symbol)

    for candidate in profile_candidates(symbol):
        candidate_payload: dict[str, Any] = {}
        candidate_earnings: list[dict[str, Any]] = []
        candidate_sources: list[str] = []

        yf_payload, yf_earnings, yf_source = await _fetch_yfinance(candidate, refresh)
        if yf_payload:
            candidate_payload = schema.merge_payloads(candidate_payload, yf_payload)
            candidate_earnings = yf_earnings or candidate_earnings
            if yf_source:
                candidate_sources.append(yf_source)
        if not candidate_earnings:
            candidate_earnings = await _fetch_finnhub_earnings(candidate)

        if not schema.has_fundamental_data(candidate_payload) or _needs_sec(candidate_payload):
            fh_payload, fh_earnings, fh_source = await _fetch_finnhub(candidate)
            if fh_payload:
                candidate_payload = schema.merge_payloads(candidate_payload, fh_payload)
                candidate_earnings = candidate_earnings or fh_earnings
                if fh_source:
                    candidate_sources.append(fh_source)

        if not schema.has_fundamental_data(candidate_payload) or _needs_sec(candidate_payload):
            sec_payload, sec_source = await _fetch_sec(candidate)
            if sec_payload:
                candidate_payload = schema.merge_payloads(candidate_payload, sec_payload)
                if sec_source:
                    candidate_sources.append(sec_source)

        if schema.has_fundamental_data(candidate_payload):
            payload = schema.merge_payloads(payload, candidate_payload)
            earnings = candidate_earnings or earnings
            for source in candidate_sources:
                if source not in sources:
                    sources.append(source)
            if candidate != primary:
                alias = candidate
            break

        errors.append(f"{candidate}: no usable provider response")

    if payload and (not payload.get("price") or not payload.get("market_cap")):
        try:
            from app.services.quotes import get_quote

            quote = await asyncio.wait_for(get_quote(session, primary), timeout=20.0)
            if quote and quote.get("price"):
                payload["price"] = safe_float(quote.get("price"))
                payload = schema.derive_metrics(payload)
        except Exception as exc:
            log.debug("Quote fallback for fundamentals failed for %s: %s", symbol, exc)

    return payload, earnings, sources, errors, alias


async def _persist_ticker(session: AsyncSession, symbol: str, payload: dict[str, Any]) -> None:
    if not (payload.get("name") or payload.get("sector") or payload.get("logo")):
        return
    ticker = await session.get(Ticker, symbol)
    if ticker is None:
        ticker = Ticker(symbol=symbol)
    placeholder = not ticker.name or ticker.name == symbol
    ticker.name = payload.get("name") or ticker.name
    ticker.sector = payload.get("sector") or ticker.sector
    ticker.industry = payload.get("industry") or ticker.industry
    ticker.logo = payload.get("logo") or ticker.logo
    if payload.get("exchange") and (not ticker.exchange or placeholder):
        from app.services.assets import normalize_exchange

        ticker.exchange = normalize_exchange(payload.get("exchange"))
    ticker.updated_at = utcnow()
    session.add(ticker)


async def _persist_earnings(
    session: AsyncSession,
    symbol: str,
    events: list[dict[str, Any]],
) -> None:
    for event in events:
        event_date = str(event.get("date") or "")[:10]
        if not event_date:
            continue
        stmt = sqlite_insert(EarningsEvent).values(
            symbol=symbol,
            date=event_date,
            eps_estimate=safe_float(event.get("eps_estimate")),
            eps_actual=safe_float(event.get("eps_actual")),
            revenue_estimate=safe_float(event.get("revenue_estimate")),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "date"],
            set_={
                "eps_estimate": safe_float(event.get("eps_estimate")),
                "eps_actual": safe_float(event.get("eps_actual")),
                "revenue_estimate": safe_float(event.get("revenue_estimate")),
            },
        )
        await session.execute(stmt)


async def get_fundamentals(
    session: AsyncSession,
    symbol: str,
    refresh: bool = False,
) -> dict[str, Any]:
    symbol = canonical(symbol)
    now = utcnow()
    snapshot = await session.get(FundamentalSnapshot, symbol)

    if snapshot and not refresh:
        if _fresh(snapshot, now):
            return _snapshot_response(snapshot, stale=False)
        # Stale: return immediately and schedule background refresh
        _schedule_refresh(symbol)
        return _snapshot_response(snapshot, stale=True)

    if snapshot is None and not refresh:
        # No data yet: return empty loading placeholder and schedule fetch
        _schedule_refresh(symbol)
        return _empty_response(symbol, error="loading")

    payload, earnings, sources, errors, alias = await _fetch_live(session, symbol, refresh)

    if schema.has_fundamental_data(payload):
        merged = schema.merge_payloads(
            snapshot.payload_json if snapshot else {},
            payload,
        )
        persisted_earnings = earnings
        if not persisted_earnings and snapshot:
            persisted_earnings = list(snapshot.earnings_json or [])
        source = "+".join(sources) or (snapshot.source if snapshot else "")
        if snapshot is None:
            snapshot = FundamentalSnapshot(symbol=symbol)
        snapshot.as_of = now
        snapshot.source = source
        snapshot.payload_json = merged
        snapshot.earnings_json = persisted_earnings
        snapshot.stale_after = now + STALE_AFTER
        snapshot.updated_at = now
        snapshot.error = ""
        session.add(snapshot)
        await _persist_ticker(session, symbol, merged)
        if persisted_earnings:
            await _persist_earnings(session, symbol, persisted_earnings)
        await session.commit()
        return {
            "symbol": symbol,
            **schema.empty_payload(),
            **merged,
            "earnings": persisted_earnings,
            "source": source,
            "as_of": iso(snapshot.as_of),
            "stale_after": iso(snapshot.stale_after),
            "updated_at": iso(snapshot.updated_at),
            "stale": False,
            "error": "",
            "alias": alias,
        }

    detail = "; ".join(errors)[:500]
    if snapshot:
        return _snapshot_response(snapshot, stale=True, error=detail, alias=alias)
    return _empty_response(symbol, error=detail)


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
