"""Point-in-time earnings-calendar features from historical report dates / EPS surprises.

Timing rules:
* A report dated D (often after the close) affects features from the first session AFTER D.
* `earn_days_to_next` uses the date of the next report. For history that is the actual next
  report date, admitted only within 30 calendar days ahead — the assumption being that companies
  confirm report dates roughly a month in advance, so the date was public by then. At serve time
  (after the last reported row) the scheduled next date from yfinance is used under the same
  30-day rule, so training and serving share one definition.

Source: yfinance `get_earnings_dates` (parsed with helpers from app.services.earnings), cached on
disk under `settings.cache_dir / "earnings_history"`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.config import settings
from app.ml.features import EARNINGS_COLUMNS
from app.services import earnings as earnings_service
from app.services.symbols import canonical, yahoo_symbol

log = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 2 * 86_400
MISSING_TTL_SECONDS = 86_400
FETCH_TIMEOUT_SECONDS = 25.0
HISTORY_LIMIT = 48  # ~12 years of quarterly reports
DAYS_SINCE_CAP = 126
DAYS_SINCE_SCALE = 63.0
DAYS_TO_NEXT_SCALE = 21.0
NEXT_KNOWN_CALENDAR_DAYS = 30
STREAK_CAP = 8


# ----------------------------------------------------------------------------- parsing

def parse_earnings_dates(frame: Any) -> dict[str, Any]:
    """yfinance earnings_dates frame -> {"reports": [...oldest first], "next_date": str|None}."""
    today = date.today().isoformat()
    reports: dict[str, dict] = {}
    upcoming: list[str] = []
    for idx, row in earnings_service._frame_rows(frame):
        day = earnings_service._day(idx)
        if not day:
            continue
        actual = earnings_service._num(row.get("Reported EPS"))
        estimate = earnings_service._num(row.get("EPS Estimate"))
        surprise = earnings_service._num(row.get("Surprise(%)"))
        if actual is None:
            if day >= today:
                upcoming.append(day)
            continue
        if surprise is None and estimate not in (None, 0):
            surprise = (actual - estimate) / abs(estimate) * 100
        reports[day] = {"date": day, "eps_actual": actual, "eps_estimate": estimate, "surprise_pct": surprise}
    return {
        "reports": [reports[d] for d in sorted(reports)],
        "next_date": min(upcoming) if upcoming else None,
    }


# ----------------------------------------------------------------------------- pure features

def earnings_feature_block(history: dict | None, index: pd.Index) -> pd.DataFrame:
    """Earnings features on `index` (sorted trading dates). No columns when no history."""
    reports = [r for r in (history or {}).get("reports") or [] if r.get("date")]
    if not reports or len(index) == 0:
        return pd.DataFrame(index=index)
    target = pd.DatetimeIndex(pd.to_datetime(index))
    n = len(target)
    report_days = pd.DatetimeIndex(pd.to_datetime([r["date"] for r in reports]))
    order = np.argsort(report_days.values, kind="mergesort")
    report_days = report_days[order]
    reports = [reports[i] for i in order]

    surprises = np.array(
        [float(r["surprise_pct"]) if r.get("surprise_pct") is not None else np.nan for r in reports]
    )
    streaks = np.zeros(len(reports))
    run = 0
    for i, s in enumerate(surprises):
        sign = 0 if not np.isfinite(s) or s == 0 else (1 if s > 0 else -1)
        if sign == 0:
            run = 0
        elif run == 0 or np.sign(run) == sign:
            run += sign
        else:
            run = sign
        streaks[i] = float(np.clip(run, -STREAK_CAP, STREAK_CAP))

    # Report i is effective from the first row strictly after its date.
    effective_pos = target.searchsorted(report_days, side="right")
    # Index of the latest effective report at each row (-1 = none yet).
    last = np.full(n, -1, dtype=int)
    for i, pos in enumerate(effective_pos):
        if pos < n:
            last[pos:] = i
    rows = np.arange(n)
    has = last >= 0
    safe_last = np.where(has, last, 0)

    days_since = np.where(has, rows - effective_pos[safe_last] + 1, np.nan)
    out = pd.DataFrame(index=target)
    out["earn_days_since"] = np.minimum(days_since, DAYS_SINCE_CAP) / DAYS_SINCE_SCALE
    out["earn_last_surprise"] = np.where(has, np.clip(surprises[safe_last] / 100.0, -1.0, 1.0), np.nan)
    out["earn_surprise_streak"] = np.where(has, streaks[safe_last], np.nan)

    # Next report on/after each row: the actual next report date, else the scheduled date.
    next_idx = report_days.searchsorted(target, side="left")
    next_dates = np.full(n, np.datetime64("NaT"), dtype="datetime64[ns]")
    in_hist = next_idx < len(report_days)
    next_dates[in_hist] = report_days.values[next_idx[in_hist]]
    scheduled = (history or {}).get("next_date")
    if scheduled:
        sched = np.datetime64(pd.Timestamp(scheduled))
        next_dates[(~in_hist) & (target.values <= sched)] = sched
    valid = ~np.isnat(next_dates)
    calendar_gap = np.full(n, np.inf)
    calendar_gap[valid] = (next_dates[valid] - target.values[valid]) / np.timedelta64(1, "D")
    known = valid & (calendar_gap <= NEXT_KNOWN_CALENDAR_DAYS)
    to_next = np.full(n, np.nan)
    if known.any():
        start = target.values[known].astype("datetime64[D]")
        end = next_dates[known].astype("datetime64[D]")
        to_next[known] = np.busday_count(start, end) / DAYS_TO_NEXT_SCALE
    out["earn_days_to_next"] = to_next
    out.index = index
    return out[EARNINGS_COLUMNS]


# ----------------------------------------------------------------------------- cache / fetch

def _cache_path(symbol: str) -> Path:
    path = Path(settings.cache_dir) / "earnings_history"
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{canonical(symbol).replace('/', '_')}.json"


def read_cached(symbol: str, *, ignore_ttl: bool = False) -> tuple[bool, dict | None]:
    path = _cache_path(symbol)
    if not path.exists():
        return False, None
    try:
        payload = json.loads(path.read_text())
    except Exception:
        return False, None
    ttl = MISSING_TTL_SECONDS if payload.get("_missing") else CACHE_TTL_SECONDS
    fresh = ignore_ttl or (time.time() - path.stat().st_mtime) < ttl
    return fresh, None if payload.get("_missing") else payload


def write_cache(symbol: str, payload: dict) -> None:
    try:
        path = _cache_path(symbol)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload))
        tmp.replace(path)
    except OSError as exc:  # pragma: no cover
        log.debug("earnings cache write failed for %s: %s", symbol, exc)


def _fetch_sync(symbol: str) -> Any:
    import yfinance as yf  # noqa: PLC0415

    return yf.Ticker(yahoo_symbol(symbol)).get_earnings_dates(limit=HISTORY_LIMIT)


_semaphores: dict[int, asyncio.Semaphore] = {}


def _semaphore() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _semaphores:
        _semaphores.clear()
        _semaphores[loop_id] = asyncio.Semaphore(3)
    return _semaphores[loop_id]


async def get_earnings_history(symbol: str, *, allow_network: bool = True) -> dict | None:
    symbol = canonical(symbol)
    fresh, payload = read_cached(symbol)
    if fresh or not allow_network:
        if not fresh:
            _, payload = read_cached(symbol, ignore_ttl=True)
        return payload
    try:
        async with _semaphore():
            frame = await asyncio.wait_for(asyncio.to_thread(_fetch_sync, symbol), FETCH_TIMEOUT_SECONDS)
        parsed = parse_earnings_dates(frame)
    except Exception as exc:
        log.info("earnings history fetch failed for %s: %s", symbol, exc)
        _, stale = read_cached(symbol, ignore_ttl=True)
        return stale
    if not parsed["reports"]:
        write_cache(symbol, {"_missing": True})
        return None
    write_cache(symbol, parsed)
    return parsed
