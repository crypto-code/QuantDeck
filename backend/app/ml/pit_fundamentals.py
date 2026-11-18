"""Point-in-time fundamentals from SEC companyfacts (XBRL).

Rules (no look-ahead):
* A fact is keyed on its `filed` date and becomes usable from the NEXT trading session.
* For each (concept, period) only the FIRST-filed value is kept, so later restatements (and the
  prior-year comparatives repeated in later filings) never leak back in time.
* Flow concepts (revenue, net income, CFO) are converted to discrete quarters: direct ~3-month
  facts, Q4 = FY - (Q1 + Q2 + Q3), and remaining gaps from YTD differences (e.g. H1 - Q1).
  A derived quarter is available only once every input has been filed.

`pit_fundamentals_frame` (pure, offline) turns a companyfacts JSON into an event frame indexed by
filed date; `fundamental_feature_block` maps it onto a trading index using the close price.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

from app.config import settings
from app.ml.features import FUNDAMENTAL_COLUMNS
from app.services import sec_edgar
from app.services.symbols import canonical

log = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 7 * 86_400
MISSING_TTL_SECONDS = 3 * 86_400
FETCH_TIMEOUT_SECONDS = 45.0
MAX_STALE_DAYS = 400  # no new filing for this long -> treat fundamentals as missing
SEC_MIN_INTERVAL = 0.13  # <= ~8 requests/second across the process
SEC_CONCURRENCY = 4

REVENUE_TAGS = sec_edgar.REVENUE_TAGS
NET_INCOME_TAGS = sec_edgar.NET_INCOME_TAGS
CFO_TAGS = sec_edgar.CFO_TAGS
EQUITY_TAGS = sec_edgar.EQUITY_TAGS
ASSET_TAGS = ("Assets",)
SHARE_TAGS_DEI = ("EntityCommonStockSharesOutstanding",)
SHARE_TAGS_GAAP = ("CommonStockSharesOutstanding",)

KEEP_TAGS = {
    "us-gaap": set(REVENUE_TAGS + NET_INCOME_TAGS + CFO_TAGS + EQUITY_TAGS + ASSET_TAGS + SHARE_TAGS_GAAP),
    "dei": set(SHARE_TAGS_DEI),
}


# ----------------------------------------------------------------------------- pure transforms

def _d(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _fact_rows(facts: dict, taxonomy: str, tags: Iterable[str], unit: str) -> list[dict]:
    """Rows across `tags` (priority order) with parsed dates; tag rank kept for tie-breaks."""
    namespace = (facts.get("facts") or facts).get(taxonomy) or {}
    out: list[dict] = []
    for rank, tag in enumerate(tags):
        node = namespace.get(tag) or {}
        for row in (node.get("units") or {}).get(unit) or []:
            val = row.get("val")
            filed = _d(row.get("filed"))
            end = _d(row.get("end"))
            if val is None or filed is None or end is None:
                continue
            try:
                val = float(val)
            except (TypeError, ValueError):
                continue
            if not np.isfinite(val):
                continue
            out.append({"start": _d(row.get("start")), "end": end, "val": val, "filed": filed, "rank": rank})
    return out


def first_filed(rows: list[dict], *, duration: bool) -> dict[tuple, dict]:
    """Keep the first-filed value per period ((start, end) for flows, end for instants)."""
    best: dict[tuple, dict] = {}
    for row in rows:
        if duration and row["start"] is None:
            continue
        key = (row["start"], row["end"]) if duration else (row["end"],)
        current = best.get(key)
        if current is None or (row["filed"], row["rank"]) < (current["filed"], current["rank"]):
            best[key] = row
    return best


def _days(start: date, end: date) -> int:
    return (end - start).days


def discrete_quarters(rows: list[dict]) -> dict[date, dict]:
    """Flow facts -> {quarter_end: {"val", "filed", "start"}} using first-filed values only."""
    periods = list(first_filed(rows, duration=True).values())
    quarters: dict[date, dict] = {}
    for row in periods:
        if 80 <= _days(row["start"], row["end"]) <= 100:
            quarters[row["end"]] = {"start": row["start"], "val": row["val"], "filed": row["filed"]}

    # Q4 = FY - (Q1 + Q2 + Q3) when three discrete quarters sit inside the fiscal year.
    for row in periods:
        if not 350 <= _days(row["start"], row["end"]) <= 380 or row["end"] in quarters:
            continue
        inside = sorted(
            (q_end, q) for q_end, q in quarters.items()
            if q["start"] >= row["start"] - timedelta(days=7) and q_end < row["end"] - timedelta(days=60)
        )
        if len(inside) != 3:
            continue
        q4_start = inside[-1][0] + timedelta(days=1)
        if not 80 <= _days(q4_start, row["end"]) <= 100:
            continue
        quarters[row["end"]] = {
            "start": q4_start,
            "val": row["val"] - sum(q["val"] for _, q in inside),
            "filed": max([row["filed"]] + [q["filed"] for _, q in inside]),
        }

    # Remaining gaps from YTD differences sharing a fiscal-year start (e.g. CFO only reported YTD).
    by_start: dict[date, list[dict]] = {}
    for row in periods:
        by_start.setdefault(row["start"], []).append(row)
    for group in by_start.values():
        group.sort(key=lambda r: r["end"])
        for prev, cur in zip(group, group[1:]):
            if cur["end"] in quarters:
                continue
            if not 80 <= _days(prev["end"], cur["end"]) <= 100:
                continue
            quarters[cur["end"]] = {
                "start": prev["end"] + timedelta(days=1),
                "val": cur["val"] - prev["val"],
                "filed": max(prev["filed"], cur["filed"]),
            }
    return quarters


def _consecutive(ends: list[date]) -> bool:
    return all(75 <= _days(a, b) <= 105 for a, b in zip(ends, ends[1:]))


def _ttm_as_of(quarters: dict[date, dict], asof: date, lag: int = 0) -> float | None:
    """Sum of the 4 latest known quarters (skipping `lag` quarters) as known on `asof`."""
    known = sorted(end for end, q in quarters.items() if q["filed"] <= asof)
    need = 4 + lag
    if len(known) < need:
        return None
    window = known[len(known) - need : len(known) - lag] if lag else known[-4:]
    if lag and not _consecutive(known[-need:]):
        return None
    if not _consecutive(window):
        return None
    return float(sum(quarters[end]["val"] for end in window))


def _instant_as_of(points: dict[tuple, dict], asof: date) -> float | None:
    known = [row for row in points.values() if row["filed"] <= asof]
    if not known:
        return None
    return float(max(known, key=lambda r: (r["end"], r["filed"]))["val"])


def pit_fundamentals_frame(facts: dict) -> pd.DataFrame:
    """Companyfacts JSON -> event frame indexed by filed date.

    Columns: revenue_ttm, revenue_ttm_prev, ni_ttm, cfo_ttm, equity, assets, shares — each the
    value as known at the end of that filed date (usable from the next session).
    """
    if not facts:
        return pd.DataFrame()
    revenue_q = discrete_quarters(_fact_rows(facts, "us-gaap", REVENUE_TAGS, "USD"))
    ni_q = discrete_quarters(_fact_rows(facts, "us-gaap", NET_INCOME_TAGS, "USD"))
    cfo_q = discrete_quarters(_fact_rows(facts, "us-gaap", CFO_TAGS, "USD"))
    equity = first_filed(_fact_rows(facts, "us-gaap", EQUITY_TAGS, "USD"), duration=False)
    assets = first_filed(_fact_rows(facts, "us-gaap", ASSET_TAGS, "USD"), duration=False)
    shares = first_filed(_fact_rows(facts, "dei", SHARE_TAGS_DEI, "shares"), duration=False)
    if not shares:
        shares = first_filed(_fact_rows(facts, "us-gaap", SHARE_TAGS_GAAP, "shares"), duration=False)

    events: set[date] = set()
    for series in (revenue_q, ni_q, cfo_q):
        events.update(q["filed"] for q in series.values())
    for points in (equity, assets, shares):
        events.update(row["filed"] for row in points.values())
    if not events:
        return pd.DataFrame()

    records = []
    for day in sorted(events):
        records.append(
            {
                "filed": pd.Timestamp(day),
                "revenue_ttm": _ttm_as_of(revenue_q, day),
                "revenue_ttm_prev": _ttm_as_of(revenue_q, day, lag=4),
                "ni_ttm": _ttm_as_of(ni_q, day),
                "cfo_ttm": _ttm_as_of(cfo_q, day),
                "equity": _instant_as_of(equity, day),
                "assets": _instant_as_of(assets, day),
                "shares": _instant_as_of(shares, day),
            }
        )
    frame = pd.DataFrame.from_records(records).set_index("filed").astype(float)
    return frame


def fundamental_feature_block(
    pit: pd.DataFrame | None,
    close: pd.Series,
    snapshot: dict | None = None,
) -> pd.DataFrame:
    """Map PIT fundamentals onto close's index. A filing on D is visible from the first row > D."""
    index = close.index
    if pit is None or pit.empty or len(index) == 0:
        return pd.DataFrame(index=index)
    target = pd.DatetimeIndex(pd.to_datetime(index))
    events = pit.sort_index().copy()
    events["_filed"] = events.index
    # strictly-after: shift availability to filed + 1 day, then as-of (<=) on trading dates
    events.index = events.index + pd.Timedelta(days=1)
    events = events[~events.index.duplicated(keep="last")]
    union = events.index.union(target)
    state = events.reindex(union).ffill().reindex(target)
    stale = (target - pd.DatetimeIndex(state["_filed"])).days > MAX_STALE_DAYS
    px = pd.to_numeric(pd.Series(close.to_numpy(), index=target), errors="coerce")
    mcap = (px * state["shares"]).where(lambda s: s > 0)
    equity = state["equity"]
    rev = state["revenue_ttm"]
    rev_prev = state["revenue_ttm_prev"]
    ni = state["ni_ttm"]
    out = pd.DataFrame(index=target)
    out["fund_rev_growth_yoy"] = rev / rev_prev.where(rev_prev > 0) - 1
    out["fund_net_margin"] = ni / rev.where(rev > 0)
    out["fund_roe"] = ni / equity.where(equity > 0)
    out["fund_earnings_yield"] = ni / mcap
    out["fund_book_to_price"] = equity / mcap
    out["fund_sales_to_price"] = rev / mcap
    out["fund_accruals"] = (ni - state["cfo_ttm"]) / state["assets"].where(state["assets"] > 0)
    out = out.replace([np.inf, -np.inf], np.nan)
    out.loc[np.asarray(stale, dtype=bool)] = np.nan
    out.index = index
    # Short interest from yfinance snapshot — static broadcast (changes weekly/monthly)
    snap = snapshot or {}
    for col, key in (("fund_short_ratio", "short_ratio"), ("fund_short_pct_float", "short_pct_float")):
        v = snap.get(key)
        out[col] = float(v) if v is not None else np.nan
    return out[[c for c in FUNDAMENTAL_COLUMNS if c in out.columns]]


# ----------------------------------------------------------------------------- disk cache / fetch

def _cache_dir() -> Path:
    path = Path(settings.cache_dir) / "companyfacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_path(symbol: str) -> Path:
    return _cache_dir() / f"{canonical(symbol).replace('/', '_')}.json"


def reduce_facts(payload: dict) -> dict:
    """Keep only the concepts we use (companyfacts for large filers is many MB)."""
    facts = (payload or {}).get("facts") or {}
    reduced = {
        taxonomy: {tag: node for tag, node in (facts.get(taxonomy) or {}).items() if tag in tags}
        for taxonomy, tags in KEEP_TAGS.items()
    }
    return {"cik": payload.get("cik"), "entityName": payload.get("entityName"), "facts": reduced}


def read_cached(symbol: str, *, ignore_ttl: bool = False) -> tuple[bool, dict | None]:
    """(fresh_hit, facts). facts is None for a cached negative result or a miss."""
    path = _cache_path(symbol)
    if not path.exists():
        return False, None
    try:
        payload = json.loads(path.read_text())
    except Exception:
        return False, None
    age = time.time() - path.stat().st_mtime
    ttl = MISSING_TTL_SECONDS if payload.get("_missing") else CACHE_TTL_SECONDS
    fresh = ignore_ttl or age < ttl
    facts = None if payload.get("_missing") else payload
    return fresh, facts


def _write_cache(symbol: str, payload: dict) -> None:
    try:
        path = _cache_path(symbol)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload))
        tmp.replace(path)
    except OSError as exc:  # pragma: no cover
        log.debug("companyfacts cache write failed for %s: %s", symbol, exc)


_limiters: dict[int, tuple[asyncio.Semaphore, asyncio.Lock]] = {}
_last_request = [0.0]


def _limiter() -> tuple[asyncio.Semaphore, asyncio.Lock]:
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _limiters:
        _limiters.clear()
        _limiters[loop_id] = (asyncio.Semaphore(SEC_CONCURRENCY), asyncio.Lock())
    return _limiters[loop_id]


async def _sec_call(coro_factory):
    semaphore, lock = _limiter()
    async with semaphore:
        async with lock:
            wait = _last_request[0] + SEC_MIN_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            _last_request[0] = time.monotonic()
        return await coro_factory()


async def _fetch_facts(symbol: str) -> dict | None:
    cik = await _sec_call(lambda: sec_edgar.cik_for(symbol))
    if not cik:
        return {"_missing": True}
    payload = await _sec_call(lambda: sec_edgar._get_json(sec_edgar.FACTS_URL.format(cik=cik), timeout=30.0))
    if not payload:
        return None  # transient failure: don't cache
    return reduce_facts(payload)


async def get_companyfacts(symbol: str, *, allow_network: bool = True) -> dict | None:
    """Reduced companyfacts from disk (<= 7 days old) or SEC; None when unavailable."""
    symbol = canonical(symbol)
    fresh, facts = read_cached(symbol)
    if fresh or not allow_network:
        if not fresh:
            _, facts = read_cached(symbol, ignore_ttl=True)  # stale beats nothing offline
        return facts
    try:
        payload = await asyncio.wait_for(_fetch_facts(symbol), timeout=FETCH_TIMEOUT_SECONDS)
    except Exception as exc:
        log.info("companyfacts fetch failed for %s: %s", symbol, exc)
        payload = None
    if payload is None:
        _, stale = read_cached(symbol, ignore_ttl=True)
        return stale
    _write_cache(symbol, payload)
    return None if payload.get("_missing") else payload


_frame_cache: dict[str, tuple[float, pd.DataFrame]] = {}


async def load_fundamental_snapshot(symbol: str, session) -> dict | None:
    """Return the latest FundamentalSnapshot.payload_json for a symbol, or None."""
    try:
        from sqlalchemy import select
        from app.models import FundamentalSnapshot
        row = (
            await session.execute(
                select(FundamentalSnapshot)
                .where(FundamentalSnapshot.symbol == canonical(symbol))
                .order_by(FundamentalSnapshot.as_of.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return dict(row.payload_json) if row and row.payload_json else None
    except Exception as exc:
        log.debug("FundamentalSnapshot load failed for %s: %s", symbol, exc)
        return None


async def load_pit_fundamentals(symbol: str, *, allow_network: bool = True) -> pd.DataFrame:
    """PIT event frame for a symbol (empty on any failure)."""
    symbol = canonical(symbol)
    path = _cache_path(symbol)
    mtime = path.stat().st_mtime if path.exists() else -1.0
    hit = _frame_cache.get(symbol)
    if hit is not None and hit[0] == mtime and mtime > 0 and time.time() - mtime < CACHE_TTL_SECONDS:
        return hit[1]
    facts = await get_companyfacts(symbol, allow_network=allow_network)
    if not facts:
        return pd.DataFrame()
    try:
        frame = pit_fundamentals_frame(facts)
    except Exception as exc:  # pragma: no cover - malformed payloads
        log.info("PIT fundamentals failed for %s: %s", symbol, exc)
        return pd.DataFrame()
    new_mtime = path.stat().st_mtime if path.exists() else -1.0
    _frame_cache[symbol] = (new_mtime, frame)
    return frame


def clear_cache() -> None:
    _frame_cache.clear()
