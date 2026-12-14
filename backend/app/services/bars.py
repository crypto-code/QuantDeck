from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Bar
from app.services import alpaca, yfinance_client
from app.services.cache import cache
from app.services.symbols import alpaca_symbol, canonical, yahoo_symbol
from app.utils import iso

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")

_refresh_tasks: dict[tuple[str, str, bool], asyncio.Task] = {}


def schedule_refresh(symbol: str, timeframe: str = "1d", force: bool = False) -> None:
    key = (symbol, timeframe, force)
    if key in _refresh_tasks and not _refresh_tasks[key].done():
        return

    async def _do() -> None:
        import app.services.bars as _m
        try:
            async with _m.SessionLocal() as s:
                if timeframe == "1d":
                    await _m.ensure_daily_bars(s, symbol, years=20, force=force)
                else:
                    await _m.ensure_intraday_bars(s, symbol, timeframe, days=30, force=force)
        except Exception as exc:
            log.debug("Background bar refresh failed for %s/%s: %s", symbol, timeframe, exc)
        finally:
            _refresh_tasks.pop(key, None)

    task = asyncio.create_task(_do())
    _refresh_tasks[key] = task
    task.add_done_callback(lambda _t: _refresh_tasks.pop(key, None))

TIMEFRAME_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "1d": 1440}


def _to_naive_utc(ts) -> datetime:
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC").to_pydatetime().replace(tzinfo=None)


def _daily_ts(ts) -> datetime:
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_convert(ET)
    return datetime.combine(stamp.date(), time.min)


def _is_partial_today(ts: datetime) -> bool:
    now_et = datetime.now(ET)
    if ts.date() != now_et.date():
        return False
    return now_et.time() < time(16, 5)


async def upsert_bars(
    session: AsyncSession,
    symbol: str,
    timeframe: str,
    rows: list[dict[str, Any]],
    source: str,
) -> int:
    if not rows:
        return 0
    symbol = canonical(symbol)
    payload = []
    for row in rows:
        payload.append(
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "ts": row["ts"],
                "open": float(row.get("open") or 0),
                "high": float(row.get("high") or 0),
                "low": float(row.get("low") or 0),
                "close": float(row.get("close") or 0),
                "volume": float(row.get("volume") or 0),
                "source": source,
                "ingested_at": datetime.utcnow(),
            }
        )
    chunk_size = 400
    for index in range(0, len(payload), chunk_size):
        chunk = payload[index : index + chunk_size]
        stmt = sqlite_insert(Bar).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Bar.symbol, Bar.timeframe, Bar.ts],
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "volume": stmt.excluded.volume,
                "source": stmt.excluded.source,
                "ingested_at": stmt.excluded.ingested_at,
            },
        )
        await session.execute(stmt)
    await session.commit()
    return len(payload)


def _frame_to_rows(df: pd.DataFrame, daily: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        ts = _daily_ts(idx) if daily else _to_naive_utc(idx)
        rows.append(
            {
                "ts": ts,
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "volume": row["volume"],
            }
        )
    return rows


async def latest_bar_ts(session: AsyncSession, symbol: str, timeframe: str = "1d") -> datetime | None:
    result = await session.execute(
        select(func.max(Bar.ts)).where(
            Bar.symbol == canonical(symbol), Bar.timeframe == timeframe
        )
    )
    return result.scalar_one_or_none()


async def ensure_daily_bars(
    session: AsyncSession,
    symbol: str,
    years: int = 20,
    force: bool = False,
) -> int:
    symbol = canonical(symbol)
    latest = await latest_bar_ts(session, symbol, "1d")
    now = datetime.utcnow()
    needs_full = force or latest is None or (now - latest) > timedelta(days=7)

    if not needs_full and latest is not None:
        today = datetime.now(ET).date()
        if latest.date() >= today - timedelta(days=1):
            return 0

    period = f"{max(1, years)}y" if needs_full else "1mo"
    df = await yfinance_client.fetch_daily(yahoo_symbol(symbol), period=period)
    source = "yfinance"
    if df.empty:
        start = (now - timedelta(days=365 * years)).strftime("%Y-%m-%dT00:00:00Z")
        bars = await alpaca.get_bars(yahoo_symbol(symbol), "1Day", start=start)
        if bars:
            df = pd.DataFrame(
                [
                    {
                        "open": b.get("o"),
                        "high": b.get("h"),
                        "low": b.get("l"),
                        "close": b.get("c"),
                        "volume": b.get("v"),
                        "_ts": b.get("t"),
                    }
                    for b in bars
                ]
            ).set_index("_ts")
            df.index = pd.to_datetime(df.index, utc=True)
            source = "alpaca"

    if df.empty:
        return 0

    rows = _frame_to_rows(df, daily=True)
    rows = [r for r in rows if not _is_partial_today(r["ts"])]
    written = await upsert_bars(session, symbol, "1d", rows, source)
    cache.set(f"bars:changed:{symbol}:1d", True, ttl=60)
    return written


async def ensure_intraday_bars(
    session: AsyncSession,
    symbol: str,
    timeframe: str = "5m",
    days: int = 5,
    force: bool = False,
) -> int:
    symbol = canonical(symbol)
    ttl = 60
    key = f"intraday:checked:{symbol}:{timeframe}"
    if not force and cache.get(key):
        return 0

    interval_map = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "60m"}
    interval = interval_map.get(timeframe, "5m")
    period = "1d" if timeframe == "1m" else ("5d" if days <= 5 else "1mo")
    df = await yfinance_client.fetch_intraday(yahoo_symbol(symbol), interval=interval, period=period)
    source = "yfinance"
    if df.empty:
        start = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")
        bars = await alpaca.get_bars(
            alpaca_symbol(symbol), timeframe, start=start, limit=10000
        )
        if bars:
            df = pd.DataFrame(
                [
                    {
                        "open": b.get("o"),
                        "high": b.get("h"),
                        "low": b.get("l"),
                        "close": b.get("c"),
                        "volume": b.get("v"),
                        "_ts": b.get("t"),
                    }
                    for b in bars
                ]
            ).set_index("_ts")
            df.index = pd.to_datetime(df.index, utc=True)
            source = "alpaca"
    if df.empty:
        return 0
    rows = _frame_to_rows(df, daily=False)
    written = await upsert_bars(session, symbol, timeframe, rows, source)
    cache.set(key, True, ttl=ttl)
    return written


async def read_bars(
    session: AsyncSession,
    symbol: str,
    timeframe: str = "1d",
    limit: int = 1500,
) -> list[dict[str, Any]]:
    symbol = canonical(symbol)
    result = await session.execute(
        select(Bar)
        .where(Bar.symbol == symbol, Bar.timeframe == timeframe)
        .order_by(Bar.ts.desc())
        .limit(limit)
    )
    bars = list(result.scalars().all())[::-1]
    out = []
    for bar in bars:
        out.append(
            {
                "time": iso(bar.ts),
                "date": bar.ts.date().isoformat(),
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "volume": bar.volume,
                "source": bar.source,
            }
        )
    return out


async def load_daily_frame(
    session: AsyncSession, symbol: str, years: int = 20
) -> pd.DataFrame:
    symbol = canonical(symbol)
    start = datetime.utcnow() - timedelta(days=int(365.25 * years))
    result = await session.execute(
        select(Bar.ts, Bar.open, Bar.high, Bar.low, Bar.close, Bar.volume)
        .where(
            Bar.symbol == symbol,
            Bar.timeframe == "1d",
            Bar.ts >= start,
        )
        .order_by(Bar.ts)
    )
    rows = result.all()
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(
        rows, columns=["ts", "open", "high", "low", "close", "volume"]
    )
    df["date"] = pd.to_datetime(df["ts"]).dt.date
    df = df.drop(columns=["ts"]).set_index("date")
    return df[~df.index.duplicated(keep="last")]


async def coverage(session: AsyncSession) -> dict[str, int]:
    result = await session.execute(
        select(Bar.timeframe, func.count(func.distinct(Bar.symbol))).group_by(Bar.timeframe)
    )
    return {tf: count for tf, count in result.all()}
