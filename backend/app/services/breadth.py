"""Market breadth over the stored universe + sector ETF performance heatmap."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Bar
from app.services.cache import cache
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

SECTOR_ETFS: list[tuple[str, str]] = [
    ("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health Care"), ("XLY", "Consumer Discretionary"),
    ("XLP", "Consumer Staples"), ("XLE", "Energy"), ("XLI", "Industrials"), ("XLB", "Materials"),
    ("XLU", "Utilities"), ("XLRE", "Real Estate"), ("XLC", "Communication Services"),
]
WINDOWS = {"1d": 1, "1w": 5, "1m": 21, "3m": 63, "6m": 126, "1y": 252}


def _num(x: Any, nd: int = 4) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return round(f, nd) if math.isfinite(f) else None


def compute_breadth(closes: pd.DataFrame) -> dict[str, Any]:
    """closes: date-indexed frame, one column per symbol (daily closes)."""
    if closes.empty or len(closes) < 2:
        return {"n": 0, "advancers": 0, "decliners": 0, "unchanged": 0, "pct_above_sma50": None,
                "pct_above_sma200": None, "new_highs_52w": 0, "new_lows_52w": 0, "ad_line": []}
    closes = closes.sort_index()
    last, prev = closes.iloc[-1], closes.iloc[-2]
    valid = last.notna() & prev.notna()
    chg = (last - prev)[valid]
    sma50 = closes.rolling(50, min_periods=50).mean().iloc[-1]
    sma200 = closes.rolling(200, min_periods=200).mean().iloc[-1]
    a50 = (last > sma50)[sma50.notna() & last.notna()]
    a200 = (last > sma200)[sma200.notna() & last.notna()]
    window = closes.iloc[-252:]
    hi, lo = window.max(), window.min()
    enough = window.notna().sum() >= 200
    daily = closes.diff()
    adv = (daily > 0).sum(axis=1) - (daily < 0).sum(axis=1)
    ad_line = adv.iloc[-120:].cumsum()
    return {
        "n": int(valid.sum()),
        "advancers": int((chg > 0).sum()),
        "decliners": int((chg < 0).sum()),
        "unchanged": int((chg == 0).sum()),
        "pct_above_sma50": _num(a50.mean() * 100, 1) if len(a50) else None,
        "pct_above_sma200": _num(a200.mean() * 100, 1) if len(a200) else None,
        "new_highs_52w": int(((last >= hi) & enough).sum()),
        "new_lows_52w": int(((last <= lo) & enough).sum()),
        "ad_line": [{"date": d.date().isoformat(), "value": int(v)} for d, v in ad_line.items()],
    }


async def _load_closes(session: AsyncSession, symbols: list[str], days: int = 400) -> pd.DataFrame:
    since = utcnow() - timedelta(days=days)
    rows = (
        await session.execute(
            select(Bar.symbol, Bar.ts, Bar.close).where(
                Bar.symbol.in_(symbols), Bar.timeframe == "1d", Bar.ts >= since
            )
        )
    ).all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["symbol", "ts", "close"])
    df["ts"] = pd.to_datetime(df["ts"]).dt.normalize()
    return df.pivot_table(index="ts", columns="symbol", values="close", aggfunc="last").sort_index()


async def market_breadth(session: AsyncSession) -> dict[str, Any]:
    cached = cache.get("breadth")
    if cached is not None:
        return cached
    symbols = settings.market_universe_list
    closes = await _load_closes(session, symbols)
    out = compute_breadth(closes)
    out["universe"] = len(symbols)
    out["as_of"] = closes.index[-1].date().isoformat() if not closes.empty else None
    cache.set("breadth", out, 600)
    return out


def _fetch_sector_closes_sync() -> pd.DataFrame:
    import yfinance as yf  # noqa: PLC0415

    tickers = [t for t, _ in SECTOR_ETFS] + ["SPY"]
    df = yf.download(tickers, period="14mo", interval="1d", auto_adjust=True, progress=False, threads=True)
    if df is None or df.empty:
        return pd.DataFrame()
    closes = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]]
    return closes.dropna(how="all")


def sector_returns(closes: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    names = dict(SECTOR_ETFS) | {"SPY": "S&P 500"}
    ytd_start = closes.index[closes.index.year == closes.index[-1].year] if not closes.empty else []
    for sym, name in names.items():
        if sym not in closes:
            continue
        s = closes[sym].dropna()
        if len(s) < 2:
            continue
        row: dict[str, Any] = {"symbol": sym, "name": name, "price": _num(s.iloc[-1], 2)}
        for key, n in WINDOWS.items():
            row[key] = _num((s.iloc[-1] / s.iloc[-1 - n] - 1) * 100, 2) if len(s) > n else None
        if len(ytd_start):
            base = s[s.index < ytd_start[0]]
            row["ytd"] = _num((s.iloc[-1] / base.iloc[-1] - 1) * 100, 2) if len(base) else None
        else:
            row["ytd"] = None
        out.append(row)
    return out


async def sector_performance() -> dict[str, Any]:
    cached = cache.get("sectors")
    if cached is not None:
        return cached
    try:
        closes = await asyncio.to_thread(_fetch_sector_closes_sync)
    except Exception as exc:
        log.warning("sector ETF fetch failed: %s", exc)
        return {"sectors": [], "windows": list(WINDOWS) + ["ytd"], "as_of": iso(utcnow()), "error": "Sector data unavailable"}
    payload = {
        "sectors": sector_returns(closes),
        "windows": list(WINDOWS) + ["ytd"],
        "as_of": closes.index[-1].date().isoformat() if not closes.empty else iso(utcnow()),
        "source": "yfinance",
    }
    if payload["sectors"]:
        cache.set("sectors", payload, 900)
    return payload
