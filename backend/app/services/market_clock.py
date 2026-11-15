from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import pandas_market_calendars as mcal

from app.services import alpaca
from app.services.cache import cache
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
PRE_OPEN = time(4, 0)
REG_OPEN = time(9, 30)
REG_CLOSE = time(16, 0)
AFTER_CLOSE = time(20, 0)

_calendar = mcal.get_calendar("NYSE")


def _schedule(start: date, end: date) -> pd.DataFrame:
    try:
        return _calendar.schedule(start_date=start, end_date=end)
    except Exception:
        return pd.DataFrame()


def _trading_days(start: date, end: date) -> list[date]:
    sched = _schedule(start, end)
    if sched.empty:
        return []
    return [d.date() if hasattr(d, "date") else d for d in sched.index]


def _next_session(now_et: datetime) -> tuple[datetime | None, datetime | None]:
    sched = _schedule(now_et.date() - timedelta(days=1), now_et.date() + timedelta(days=14))
    if sched.empty:
        return None, None
    for idx, row in sched.iterrows():
        market_open = row["market_open"].to_pydatetime()
        market_close = row["market_close"].to_pydatetime()
        if market_close > now_et:
            return market_open, market_close
    return None, None


def _local_state() -> dict[str, Any]:
    now_et = datetime.now(ET)
    today = now_et.date()
    start = today - timedelta(days=2)
    end = today + timedelta(days=14)
    sched = _schedule(start, end)
    trading_days = set(_trading_days(start, end))
    is_trading_day = today in trading_days

    holiday_name = None
    if not is_trading_day and now_et.weekday() < 5:
        holiday_name = "NYSE Holiday"

    next_open_et, next_close_et = _next_session(now_et)
    now_clock = now_et.time()

    if is_trading_day:
        if REG_OPEN <= now_clock < REG_CLOSE:
            status, session = "open", "regular"
        elif PRE_OPEN <= now_clock < REG_OPEN:
            status, session = "pre", "pre"
        elif REG_CLOSE <= now_clock < AFTER_CLOSE:
            status, session = "after", "post"
        else:
            status, session = "closed", "closed"
    else:
        status, session = ("holiday", "closed") if holiday_name else ("closed", "closed")

    labels = {
        "open": "Market Open",
        "pre": "Pre-Market",
        "after": "After Hours",
        "closed": "Market Closed",
        "holiday": "Holiday",
    }

    if is_trading_day and now_clock < REG_OPEN:
        seconds_to_open = int(
            (
                datetime.combine(today, REG_OPEN, ET) - now_et
            ).total_seconds()
        )
    elif next_open_et is not None:
        seconds_to_open = int((next_open_et - now_et).total_seconds())
    else:
        seconds_to_open = None

    if status == "open":
        seconds_to_close = int(
            (datetime.combine(today, REG_CLOSE, ET) - now_et).total_seconds()
        )
    elif next_close_et is not None and status in ("pre", "closed", "holiday"):
        seconds_to_close = int((next_close_et - now_et).total_seconds())
    else:
        seconds_to_close = None

    return {
        "status": status,
        "session": session,
        "is_open": status == "open",
        "label": labels[status],
        "server_time": iso(utcnow()),
        "et_time": now_et.isoformat(),
        "et_clock": now_et.strftime("%I:%M:%S %p ET").lstrip("0"),
        "et_date": today.isoformat(),
        "next_open": iso(next_open_et.astimezone(UTC)) if next_open_et else None,
        "next_close": iso(next_close_et.astimezone(UTC)) if next_close_et else None,
        "seconds_to_open": seconds_to_open,
        "seconds_to_close": seconds_to_close,
        "holiday": holiday_name,
        "source": "calendar",
    }


async def get_market_state(force: bool = False) -> dict[str, Any]:
    key = "market:state"
    if not force:
        cached = cache.get(key)
        if cached is not None:
            return cached

    state = await asyncio_safe_local_state()
    clock = await alpaca.get_clock()
    if clock:
        try:
            state["is_open"] = bool(clock.get("is_open"))
            state["next_open"] = clock.get("next_open")
            state["next_close"] = clock.get("next_close")
            state["source"] = "alpaca"
            if clock.get("is_open") and state["status"] not in ("pre", "after"):
                state["status"] = "open"
                state["session"] = "regular"
                state["label"] = "Market Open"
                next_close = clock.get("next_close")
                if next_close:
                    close_dt = datetime.fromisoformat(next_close.replace("Z", "+00:00"))
                    state["seconds_to_close"] = max(
                        0, int((close_dt - datetime.now(UTC)).total_seconds())
                    )
        except Exception as exc:  # pragma: no cover
            log.debug("Unable to merge Alpaca clock: %s", exc)

    cache.set(key, state, ttl=15)
    return state


async def asyncio_safe_local_state() -> dict[str, Any]:
    import asyncio

    return await asyncio.to_thread(_local_state)


async def is_market_open() -> bool:
    return bool((await get_market_state()).get("is_open"))


async def is_extended_session() -> bool:
    state = await get_market_state()
    return state["status"] in ("pre", "open", "after")


def poll_interval() -> int:
    return 5
