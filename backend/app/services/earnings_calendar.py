from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.utils import safe_float, iso, utcnow

log = logging.getLogger(__name__)



def _fetch_calendar_for_symbol(symbol: str, today: datetime, cutoff: datetime) -> dict | None:
    """Fetch upcoming earnings for a single symbol (sync, runs in thread)."""
    import yfinance as yf  # noqa: PLC0415

    try:
        ticker = yf.Ticker(symbol)

        cal = ticker.calendar
        name = symbol  # caller substitutes the stored company name

        # Parse calendar dict
        event_date: str | None = None
        eps_estimate: float | None = None
        revenue_estimate: float | None = None
        confirmed = False

        if isinstance(cal, dict):
            # yfinance calendar format: {'Earnings Date': [...], 'Earnings Average': ..., 'Revenue Average': ...}
            dates = cal.get("Earnings Date") or []
            if dates:
                raw_date = dates[0] if isinstance(dates, list) else dates
                try:
                    if hasattr(raw_date, "date"):
                        dt = raw_date.date()
                    else:
                        from datetime import date  # noqa: PLC0415
                        dt = date.fromisoformat(str(raw_date)[:10])
                    event_date = dt.isoformat()
                    confirmed = True
                except Exception:
                    pass
            eps_estimate = safe_float(cal.get("Earnings Average") or cal.get("EPS Estimate"))
            rev_avg = cal.get("Revenue Average") or cal.get("Revenue Estimate")
            revenue_estimate = safe_float(rev_avg)

        # Fallback: use earnings_dates
        if not event_date:
            try:
                ed = ticker.earnings_dates
                if ed is not None and not ed.empty:
                    for idx in ed.index:
                        try:
                            if hasattr(idx, "date"):
                                dt = idx.date()
                            else:
                                from datetime import date as dt_cls  # noqa: PLC0415
                                dt = dt_cls.fromisoformat(str(idx)[:10])
                            if today.date() <= dt <= cutoff.date():
                                event_date = dt.isoformat()
                                # EPS estimate from column if present
                                row = ed.loc[idx]
                                eps_col = row.get("EPS Estimate") or row.get("epsEstimate")
                                if eps_col is not None:
                                    eps_estimate = safe_float(eps_col)
                                break
                        except Exception:
                            continue
            except Exception:
                pass

        if not event_date:
            return None

        # Check if within 60-day window
        try:
            from datetime import date as dt_cls  # noqa: PLC0415
            ev_date = dt_cls.fromisoformat(event_date)
            if not (today.date() <= ev_date <= cutoff.date()):
                return None
        except Exception:
            return None

        return {
            "symbol": symbol,
            "name": name,
            "date": event_date,
            "eps_estimate": eps_estimate,
            "revenue_estimate": revenue_estimate,
            "confirmed": confirmed,
        }
    except Exception as exc:
        log.debug("earnings calendar fetch failed for %s: %s", symbol, exc)
        return None


_SYMBOL_TTL = 6 * 3600  # per-symbol result (including "no event") cache
_EMPTY_TTL = 300  # an all-empty result usually means yfinance was throttled - retry soon
_WORKERS = 8
_symbol_cache: dict[str, tuple[dict | None, float]] = {}
_inflight: dict[str, asyncio.Future] = {}


def _fetch_calendar_batch(symbols: list[str]) -> dict[str, dict | None]:
    """Fetch upcoming earnings for many symbols in a bounded thread pool (sync)."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    today = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = today + timedelta(days=60)

    def one(symbol: str) -> tuple[str, dict | None]:
        try:
            return symbol, _fetch_calendar_for_symbol(symbol, today, cutoff)
        except Exception as exc:  # pragma: no cover - defensive
            log.debug("calendar batch error for %s: %s", symbol, exc)
            return symbol, None

    with ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="earn-cal") as pool:
        return dict(pool.map(one, symbols))


async def _load_symbols(symbols: list[str]) -> dict[str, dict | None]:
    """Per-symbol cache + single-flight so concurrent cold requests share one fetch."""
    now = time.time()
    out: dict[str, dict | None] = {}
    missing: list[str] = []
    waiting: list[tuple[str, asyncio.Future]] = []
    for sym in dict.fromkeys(symbols):
        hit = _symbol_cache.get(sym)
        if hit is not None and now - hit[1] < _SYMBOL_TTL:
            out[sym] = hit[0]
        elif sym in _inflight:
            waiting.append((sym, _inflight[sym]))
        else:
            missing.append(sym)

    if missing:
        loop = asyncio.get_running_loop()
        futures = {sym: loop.create_future() for sym in missing}
        _inflight.update(futures)
        try:
            fetched = await asyncio.to_thread(_fetch_calendar_batch, missing)
        except Exception as exc:
            log.warning("earnings calendar fetch failed: %s", exc)
            fetched = {}
        finally:
            for sym in missing:
                _inflight.pop(sym, None)
        got_any = any(v is not None for v in fetched.values())
        stamp = time.time()
        for sym in missing:
            event = fetched.get(sym)
            # If nothing at all came back, cache the "no event" answers only briefly.
            ts = stamp if got_any else stamp - _SYMBOL_TTL + _EMPTY_TTL
            if sym in fetched:
                _symbol_cache[sym] = (event, ts)
            out[sym] = event
            if not futures[sym].done():
                futures[sym].set_result(event)

    for sym, fut in waiting:
        try:
            out[sym] = await fut
        except Exception:
            out[sym] = None
    return out


async def get_earnings_calendar(symbols: list[str], names: dict[str, str] | None = None) -> dict:
    """Upcoming earnings (next 60 days) for ``symbols``; ``names`` maps symbol -> company name."""
    names = names or {}
    by_symbol = await _load_symbols(symbols)
    today = datetime.now(timezone.utc).replace(tzinfo=None).date().isoformat()
    events = []
    for sym, event in by_symbol.items():
        if not event or (event.get("date") or "") < today:
            continue
        events.append({**event, "name": names.get(sym) or event.get("name") or sym})
    events.sort(key=lambda e: (e.get("date") or "", e["symbol"]))
    return {"events": events, "as_of": iso(utcnow())}


async def warm_cache(symbols: list[str]) -> int:
    """Pre-populate the per-symbol cache (scheduler job)."""
    for sym in symbols:
        _symbol_cache.pop(sym, None)
    data = await _load_symbols(symbols)
    return sum(1 for v in data.values() if v)
