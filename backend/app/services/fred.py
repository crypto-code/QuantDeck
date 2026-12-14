"""FRED macro series (free `fredgraph.csv` endpoint - no API key needed) + release calendar.

Observations are persisted to `MacroObservation` so history survives restarts and the ML
macro features can read them point-in-time.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
from datetime import date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import MacroObservation
from app.services.cache import cache
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_API = "https://api.stlouisfed.org/fred"

SERIES: dict[str, dict[str, str]] = {
    "VIXCLS": {"label": "VIX", "unit": "index", "group": "risk"},
    "DGS3MO": {"label": "3M Treasury", "unit": "pct", "group": "rates"},
    "DGS2": {"label": "2Y Treasury", "unit": "pct", "group": "rates"},
    "DGS10": {"label": "10Y Treasury", "unit": "pct", "group": "rates"},
    "DGS30": {"label": "30Y Treasury", "unit": "pct", "group": "rates"},
    "T10Y2Y": {"label": "10Y-2Y spread", "unit": "pct", "group": "rates"},
    "BAMLH0A0HYM2": {"label": "HY OAS", "unit": "pct", "group": "credit"},
    "DTWEXBGS": {"label": "Broad USD index", "unit": "index", "group": "fx"},
    "DCOILWTICO": {"label": "WTI crude", "unit": "usd", "group": "commodities"},
}
CURVE = [("DGS3MO", 0.25), ("DGS2", 2.0), ("DGS10", 10.0), ("DGS30", 30.0)]

# Federal Reserve published FOMC schedule (second day = statement day).
FOMC_DATES = [
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17",
    "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
]


def parse_fred_csv(text: str, series_id: str) -> list[tuple[str, float | None]]:
    """Parse fredgraph.csv -> [(YYYY-MM-DD, value|None)]. Missing values are '.' or ''."""
    out: list[tuple[str, float | None]] = []
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or len(header) < 2 or series_id not in header[1]:
        raise ValueError(f"unexpected FRED header for {series_id}: {header}")
    for row in reader:
        if len(row) < 2 or not row[0]:
            continue
        raw = row[1].strip()
        try:
            value = float(raw) if raw not in ("", ".") else None
        except ValueError:
            value = None
        out.append((row[0][:10], value))
    return out


async def _fetch_series(client: httpx.AsyncClient, series_id: str, start: str) -> list[tuple[str, float | None]]:
    r = await client.get(FRED_CSV, params={"id": series_id, "cosd": start})
    r.raise_for_status()
    return parse_fred_csv(r.text, series_id)


async def refresh_series(session: AsyncSession, series: list[str] | None = None, years: int = 6) -> dict[str, int]:
    """Fetch each series (incrementally after the first load) and upsert observations."""
    series = series or list(SERIES)
    counts: dict[str, int] = {}
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": "QuantDeck/1.0"}) as client:
        full_start = date.today() - timedelta(days=365 * years)
        for sid in series:
            first, last = (
                await session.execute(
                    select(func.min(MacroObservation.date), func.max(MacroObservation.date)).where(
                        MacroObservation.series_id == sid
                    )
                )
            ).one()
            # Incremental after the first load, unless older history is missing (backfill).
            backfilled = first is not None and date.fromisoformat(first) <= full_start + timedelta(days=10)
            start = (
                (date.fromisoformat(last) - timedelta(days=14)).isoformat()
                if last and backfilled
                else full_start.isoformat()
            )
            try:
                rows = await _fetch_series(client, sid, start)
            except Exception as exc:
                log.warning("FRED %s fetch failed: %s", sid, exc)
                counts[sid] = -1
                continue
            now = utcnow()
            payload = [{"series_id": sid, "date": d, "value": v, "fetched_at": now} for d, v in rows]
            for i in range(0, len(payload), 400):
                stmt = sqlite_insert(MacroObservation).values(payload[i : i + 400])
                stmt = stmt.on_conflict_do_update(
                    index_elements=["series_id", "date"],
                    set_={"value": stmt.excluded.value, "fetched_at": stmt.excluded.fetched_at},
                )
                await session.execute(stmt)
            await session.commit()
            counts[sid] = len(payload)
            await asyncio.sleep(0.2)  # be polite
    return counts


async def load_history(session: AsyncSession, series: list[str], days: int = 365 * 2) -> dict[str, list[dict[str, Any]]]:
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = (
        await session.execute(
            select(MacroObservation.series_id, MacroObservation.date, MacroObservation.value)
            .where(MacroObservation.series_id.in_(series), MacroObservation.date >= since)
            .order_by(MacroObservation.series_id, MacroObservation.date)
        )
    ).all()
    out: dict[str, list[dict[str, Any]]] = {s: [] for s in series}
    for sid, d, v in rows:
        if v is not None:
            out[sid].append({"date": d, "value": v})
    return out


def _latest_and_change(points: list[dict[str, Any]], back: int = 20) -> dict[str, Any]:
    if not points:
        return {"value": None, "date": None, "change": None}
    last = points[-1]
    prev = points[-1 - back] if len(points) > back else points[0]
    return {"value": last["value"], "date": last["date"], "change": round(last["value"] - prev["value"], 4)}


async def macro_history(session: AsyncSession, series: list[str] | None = None, days: int = 730) -> dict[str, Any]:
    series = [s for s in (series or list(SERIES)) if s in SERIES]
    hist = await load_history(session, series, days)
    missing = [sid for sid in series if not hist.get(sid)]
    if missing:
        # first run (or a series never fetched): populate synchronously so the page isn't empty
        await refresh_series(session, missing)
        hist = await load_history(session, series, days)
    out_series = []
    for sid in series:
        meta = SERIES[sid]
        pts = hist.get(sid, [])
        out_series.append({"id": sid, **meta, **_latest_and_change(pts), "points": pts})

    curve = []
    curve_prev = []
    for sid, tenor in CURVE:
        pts = hist.get(sid) or []
        if pts:
            curve.append({"tenor": tenor, "series": sid, "value": pts[-1]["value"]})
            # one month ago for comparison
            prev = pts[-22] if len(pts) > 22 else pts[0]
            curve_prev.append({"tenor": tenor, "series": sid, "value": prev["value"]})
    return {
        "series": out_series,
        "curve": {"current": curve, "month_ago": curve_prev},
        "source": "FRED",
        "as_of": iso(utcnow()),
    }


# -- release calendar ---------------------------------------------------------

def _first_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7)


def static_releases(start: date, end: date) -> list[dict[str, Any]]:
    """Rule-of-thumb schedule used when no FRED API key is configured. Labelled 'estimated'."""
    events: list[dict[str, Any]] = []
    for d in FOMC_DATES:
        dd = date.fromisoformat(d)
        if start <= dd <= end:
            events.append({"date": d, "name": "FOMC rate decision", "kind": "fomc", "source": "federalreserve.gov", "confirmed": True})
    y, m = start.year, start.month
    while date(y, m, 1) <= end:
        rules = [
            (_first_weekday(y, m, 4), "Employment Situation (NFP)", "jobs"),  # first Friday
            (date(y, m, 1) + timedelta(days=11), "CPI", "inflation"),  # ~12th
            (date(y, m, 1) + timedelta(days=13), "PPI", "inflation"),
            (date(y, m, 1) + timedelta(days=15), "Retail Sales", "consumption"),
            (date(y, m, 1) + timedelta(days=27), "PCE / Personal Income", "inflation"),
        ]
        for d, name, kind in rules:
            while d.weekday() >= 5:
                d += timedelta(days=1)
            if start <= d <= end:
                events.append({"date": d.isoformat(), "name": name, "kind": kind, "source": "estimated", "confirmed": False})
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return sorted(events, key=lambda e: e["date"])


_RELEASE_IDS = {  # FRED release ids -> display
    50: ("Employment Situation (NFP)", "jobs"),
    10: ("CPI", "inflation"),
    46: ("PPI", "inflation"),
    9: ("Retail Sales", "consumption"),
    54: ("PCE / Personal Income", "inflation"),
    53: ("GDP", "growth"),
    13: ("Industrial Production", "growth"),
    180: ("Jobless Claims", "jobs"),
}


async def _fred_api_releases(start: date, end: date) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=20) as client:
        for rid, (name, kind) in _RELEASE_IDS.items():
            r = await client.get(
                f"{FRED_API}/release/dates",
                params={
                    "release_id": rid, "api_key": settings.fred_api_key, "file_type": "json",
                    "realtime_start": start.isoformat(), "realtime_end": end.isoformat(),
                    "include_release_dates_with_no_data": "true", "sort_order": "asc",
                },
            )
            r.raise_for_status()
            for item in r.json().get("release_dates", []):
                d = item.get("date")
                if d and start.isoformat() <= d <= end.isoformat():
                    events.append({"date": d, "name": name, "kind": kind, "source": "FRED", "confirmed": True})
    return events


async def release_calendar(days: int = 45) -> dict[str, Any]:
    start = date.today()
    end = start + timedelta(days=days)
    key = f"fred:releases:{start}:{days}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    events: list[dict[str, Any]]
    source = "static"
    error = None
    if settings.fred_api_key:
        try:
            events = await _fred_api_releases(start, end)
            events += [e for e in static_releases(start, end) if e["kind"] == "fomc"]
            source = "FRED"
        except Exception as exc:
            log.warning("FRED release calendar failed: %s", exc)
            error = "FRED API unavailable; showing estimated schedule"
            events = static_releases(start, end)
    else:
        events = static_releases(start, end)
    payload: dict[str, Any] = {"events": sorted(events, key=lambda e: e["date"]), "source": source, "as_of": iso(utcnow())}
    if error:
        payload["error"] = error
    cache.set(key, payload, 6 * 3600 if not error else 300)
    return payload


async def latest_values(session: AsyncSession, as_of: datetime | None = None) -> dict[str, float]:
    """Latest observation per series (strictly before `as_of` date, if given) - for ML features."""
    out: dict[str, float] = {}
    cutoff = as_of.date().isoformat() if as_of else None
    for sid in SERIES:
        q = select(MacroObservation.value).where(MacroObservation.series_id == sid, MacroObservation.value.is_not(None))
        if cutoff:
            q = q.where(MacroObservation.date < cutoff)
        v = (await session.execute(q.order_by(MacroObservation.date.desc()).limit(1))).scalar_one_or_none()
        if v is not None:
            out[sid] = float(v)
    return out
