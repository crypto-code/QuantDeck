from __future__ import annotations

import asyncio
import logging
from typing import Any

import pandas as pd
import yfinance as yf

from app.services.cache import cache
from app.services.fundamental_schema import normalize_yahoo_info
from app.utils import safe_float

log = logging.getLogger(__name__)


def _clean_history(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.rename(columns={c: c.lower().replace(" ", "_") for c in df.columns})
    needed = {"open", "high", "low", "close", "volume"}
    if not needed.issubset(set(df.columns)):
        return pd.DataFrame()
    df = df[list(needed)].copy()
    df.index = pd.to_datetime(df.index, utc=True)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["close"])
    return df


def _fetch_daily_sync(symbol: str, period: str = "20y") -> pd.DataFrame:
    try:
        ticker = yf.Ticker(symbol)
        return _clean_history(ticker.history(period=period, interval="1d", auto_adjust=True))
    except Exception as exc:  # pragma: no cover
        log.warning("yfinance history failed for %s: %s", symbol, exc)
        return pd.DataFrame()


async def fetch_daily(symbol: str, period: str = "20y") -> pd.DataFrame:
    key = f"yf:hist:{symbol}:{period}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    df = await asyncio.to_thread(_fetch_daily_sync, symbol, period)
    if not df.empty:
        cache.set(key, df, ttl=900)
    return df


def _fetch_intraday_sync(symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
    try:
        ticker = yf.Ticker(symbol)
        return _clean_history(ticker.history(period=period, interval=interval, auto_adjust=False))
    except Exception as exc:  # pragma: no cover
        log.warning("yfinance intraday failed for %s: %s", symbol, exc)
        return pd.DataFrame()


async def fetch_intraday(symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
    return await asyncio.to_thread(_fetch_intraday_sync, symbol, interval, period)


def _fetch_bulk_sync(symbols: list[str], period: str = "20y") -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    if not symbols:
        return out
    try:
        data = yf.download(
            tickers=" ".join(symbols),
            period=period,
            interval="1d",
            auto_adjust=True,
            group_by="ticker",
            threads=True,
            progress=False,
            actions=False,
        )
    except Exception as exc:  # pragma: no cover
        log.warning("yfinance bulk download failed: %s", exc)
        return out
    if data is None or data.empty:
        return out
    for symbol in symbols:
        try:
            if isinstance(data.columns, pd.MultiIndex):
                if symbol not in data.columns.get_level_values(0):
                    continue
                df = data[symbol].copy()
            else:
                df = data.copy()
            cleaned = _clean_history(df)
            if not cleaned.empty:
                out[symbol] = cleaned
        except Exception:
            continue
    return out


async def fetch_daily_bulk(symbols: list[str], period: str = "20y") -> dict[str, pd.DataFrame]:
    key = f"yf:bulk:{','.join(sorted(symbols))}:{period}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    result = await asyncio.to_thread(_fetch_bulk_sync, symbols, period)
    if result:
        cache.set(key, result, ttl=1800)
    return result


def _info_sync(symbol: str) -> dict[str, Any]:
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info or {}
        normalized = normalize_yahoo_info(info)
        normalized["symbol"] = symbol.upper()
        normalized["quote_type"] = info.get("quoteType") or "EQUITY"
        normalized["fifty_day_average"] = safe_float(info.get("fiftyDayAverage"))
        normalized["two_hundred_day_average"] = safe_float(info.get("twoHundredDayAverage"))
        normalized["avg_volume"] = safe_float(info.get("averageVolume"))
        return normalized
    except Exception as exc:  # pragma: no cover
        log.warning("yfinance info failed for %s: %s", symbol, exc)
        return {"symbol": symbol.upper()}


async def fetch_info(symbol: str, refresh: bool = False) -> dict[str, Any]:
    key = f"yf:info:{symbol}"
    if not refresh:
        cached = cache.get(key)
        if cached is not None:
            return cached
    info = await asyncio.to_thread(_info_sync, symbol)
    if info.get("name"):
        cache.set(key, info, ttl=3600)
    return info


def _earnings_sync(symbol: str) -> list[dict[str, Any]]:
    try:
        ticker = yf.Ticker(symbol)
        df = ticker.get_earnings_dates(limit=12)
        if df is None or df.empty:
            return []
        df = df.reset_index()
        rows = []
        for _, row in df.iterrows():
            dt = row.get("Earnings Date")
            if pd.isna(dt):
                continue
            rows.append(
                {
                    "date": pd.Timestamp(dt).date().isoformat(),
                    "eps_estimate": safe_float(row.get("EPS Estimate")),
                    "eps_actual": safe_float(row.get("Reported EPS")),
                    "surprise_pct": safe_float(row.get("Surprise(%)")),
                }
            )
        return rows
    except Exception:
        return []


async def fetch_earnings(symbol: str, refresh: bool = False) -> list[dict[str, Any]]:
    key = f"yf:earnings:{symbol}"
    if not refresh:
        cached = cache.get(key)
        if cached is not None:
            return cached
    rows = await asyncio.to_thread(_earnings_sync, symbol)
    if rows:
        cache.set(key, rows, ttl=3600)
    return rows


def _news_sync(symbol: str) -> list[dict[str, Any]]:
    try:
        ticker = yf.Ticker(symbol)
        items = ticker.news or []
        out = []
        for item in items:
            content = item.get("content") or item
            out.append(content)
        return out
    except Exception:
        return []


async def fetch_news(symbol: str) -> list[dict[str, Any]]:
    return await asyncio.to_thread(_news_sync, symbol)
