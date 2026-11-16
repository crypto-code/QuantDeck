"""Stock screener: build a one-row-per-symbol metrics frame and filter/sort it."""
from __future__ import annotations

import hashlib
import math
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Bar, FundamentalSnapshot, PredictionCache, Ticker, TickerSignalDaily
from app.services.cache import cache
from app.services.fundamental_schema import derive_metrics
from app.services.peers import _display_name, _extract_metrics
from app.utils import iso, safe_float, utcnow

CACHE_TTL = 600.0
DEFAULT_LIMIT = 200
MAX_LIMIT = 2000
# 252 trading days for 12-1 momentum needs ~370 calendar days of history.
BAR_LOOKBACK_DAYS = 380

FIELDS: dict[str, dict[str, str]] = {
    # identity
    "symbol": {"label": "Symbol", "kind": "str", "group": "info"},
    "name": {"label": "Name", "kind": "str", "group": "info"},
    "sector": {"label": "Sector", "kind": "str", "group": "info"},
    "exchange": {"label": "Exchange", "kind": "str", "group": "info"},
    # fundamentals
    "market_cap": {"label": "Market cap", "kind": "money", "group": "fundamentals"},
    "pe_ttm": {"label": "P/E (TTM)", "kind": "ratio", "group": "fundamentals"},
    "pb": {"label": "P/B", "kind": "ratio", "group": "fundamentals"},
    "ps": {"label": "P/S", "kind": "ratio", "group": "fundamentals"},
    "ev_to_ebitda": {"label": "EV/EBITDA", "kind": "ratio", "group": "fundamentals"},
    "revenue_growth": {"label": "Revenue growth", "kind": "pct", "group": "fundamentals"},
    "profit_margin": {"label": "Profit margin", "kind": "pct", "group": "fundamentals"},
    "roe": {"label": "ROE", "kind": "pct", "group": "fundamentals"},
    "beta": {"label": "Beta", "kind": "num", "group": "fundamentals"},
    "dividend_yield": {"label": "Dividend yield", "kind": "pct", "group": "fundamentals"},
    # momentum / technicals
    "price": {"label": "Price", "kind": "money", "group": "technicals"},
    "ret_1m": {"label": "Return 1M", "kind": "pct", "group": "momentum"},
    "ret_3m": {"label": "Return 3M", "kind": "pct", "group": "momentum"},
    "ret_6m": {"label": "Return 6M", "kind": "pct", "group": "momentum"},
    "mom_12_1": {"label": "Momentum 12-1", "kind": "pct", "group": "momentum"},
    "dist_sma50": {"label": "Dist. from SMA50", "kind": "pct", "group": "technicals"},
    "dist_sma200": {"label": "Dist. from SMA200", "kind": "pct", "group": "technicals"},
    # signals
    "sentiment": {"label": "News sentiment (7d EMA)", "kind": "num", "group": "signals"},
    "forecast_h5": {"label": "Forecast 5D return", "kind": "pct", "group": "signals"},
}

STR_FIELDS = [k for k, v in FIELDS.items() if v["kind"] == "str"]
NUM_FIELDS = [k for k, v in FIELDS.items() if v["kind"] != "str"]
COLUMNS = list(FIELDS.keys())


def empty_frame() -> pd.DataFrame:
    df = pd.DataFrame({c: pd.Series(dtype="object" if c in STR_FIELDS else "float64") for c in COLUMNS})
    df.attrs["as_of"] = None
    return df


def _ret(closes: np.ndarray, back: int, end_back: int = 0) -> float:
    """Simple return from `back` trading days ago to `end_back` trading days ago."""
    n = len(closes)
    if n <= back:
        return math.nan
    start = closes[n - 1 - back]
    end = closes[n - 1 - end_back]
    if not start or start <= 0:
        return math.nan
    return float(end / start - 1.0)


def _dist_sma(closes: np.ndarray, window: int) -> float:
    if len(closes) < window:
        return math.nan
    sma = float(np.mean(closes[-window:]))
    if sma <= 0:
        return math.nan
    return float(closes[-1] / sma - 1.0)


def _price_metrics(closes: np.ndarray) -> dict[str, float]:
    return {
        "price": float(closes[-1]) if len(closes) else math.nan,
        "ret_1m": _ret(closes, 21),
        "ret_3m": _ret(closes, 63),
        "ret_6m": _ret(closes, 126),
        "mom_12_1": _ret(closes, 252, 21),
        "dist_sma50": _dist_sma(closes, 50),
        "dist_sma200": _dist_sma(closes, 200),
    }


def _cache_key(symbols: list[str] | None) -> str:
    if symbols is None:
        return "screener:frame:all"
    digest = hashlib.sha1(",".join(sorted(set(symbols))).encode()).hexdigest()
    return f"screener:frame:{digest}"


async def build_universe_frame(session: AsyncSession, symbols: list[str] | None = None) -> pd.DataFrame:
    key = _cache_key(symbols)
    cached = cache.get(key)
    if cached is not None:
        return cached.copy()

    snap_stmt = select(FundamentalSnapshot)
    if symbols is not None:
        snap_stmt = snap_stmt.where(FundamentalSnapshot.symbol.in_([s.upper() for s in symbols]))
    snaps = {s.symbol: s for s in (await session.execute(snap_stmt)).scalars()}
    universe = sorted(snaps)
    if not universe:
        df = empty_frame()
        df.attrs["as_of"] = iso(utcnow())
        cache.set(key, df, CACHE_TTL)
        return df.copy()

    tickers = {
        t.symbol: t
        for t in (await session.execute(select(Ticker).where(Ticker.symbol.in_(universe)))).scalars()
    }

    # Daily bars for every symbol in ONE query.
    cutoff = utcnow() - timedelta(days=BAR_LOOKBACK_DAYS)
    bar_rows = (
        await session.execute(
            select(Bar.symbol, Bar.ts, Bar.close)
            .where(Bar.symbol.in_(universe), Bar.timeframe == "1d", Bar.ts >= cutoff)
            .order_by(Bar.symbol, Bar.ts)
        )
    ).all()
    closes_by_symbol: dict[str, list[float]] = {}
    for sym, _ts, close in bar_rows:
        c = safe_float(close)
        if c is not None and c > 0:
            closes_by_symbol.setdefault(sym, []).append(c)

    # Latest sentiment per symbol (7-day EMA of news sentiment).
    latest_sig = (
        select(TickerSignalDaily.symbol, func.max(TickerSignalDaily.date).label("d"))
        .where(TickerSignalDaily.symbol.in_(universe))
        .group_by(TickerSignalDaily.symbol)
        .subquery()
    )
    sentiment = {
        sym: safe_float(val)
        for sym, val in (
            await session.execute(
                select(TickerSignalDaily.symbol, TickerSignalDaily.sentiment_ema_7).join(
                    latest_sig,
                    (TickerSignalDaily.symbol == latest_sig.c.symbol)
                    & (TickerSignalDaily.date == latest_sig.c.d),
                )
            )
        ).all()
    }

    forecasts: dict[str, float | None] = {}
    for sym, payload in (
        await session.execute(
            select(PredictionCache.symbol, PredictionCache.payload_json).where(
                PredictionCache.symbol.in_(universe), PredictionCache.horizon == 5
            )
        )
    ).all():
        forecasts[sym] = safe_float((payload or {}).get("expected_return"))

    records: list[dict[str, Any]] = []
    for sym in universe:
        snap = snaps[sym]
        ticker = tickers.get(sym)
        payload = dict(snap.payload_json or {})
        metrics = _extract_metrics(payload)
        derived = derive_metrics(payload)
        for k in metrics:  # fall back to provider-supplied values
            if metrics[k] is None:
                metrics[k] = safe_float(derived.get(k))
        sector = (ticker.sector if ticker and ticker.sector else "") or str(derived.get("sector") or "")
        closes = np.asarray(closes_by_symbol.get(sym, []), dtype=float)
        row: dict[str, Any] = {
            "symbol": sym,
            "name": _display_name(snap, ticker),
            "sector": sector,
            "exchange": (ticker.exchange if ticker else "") or str(payload.get("exchange") or ""),
            **{k: (math.nan if v is None else v) for k, v in metrics.items()},
            "dividend_yield": safe_float(derived.get("dividend_yield"), math.nan),
            "sentiment": sentiment.get(sym) if sentiment.get(sym) is not None else math.nan,
            "forecast_h5": forecasts.get(sym) if forecasts.get(sym) is not None else math.nan,
        }
        if len(closes):
            row.update(_price_metrics(closes))
        else:
            row["price"] = safe_float(derived.get("price"), math.nan)
        records.append(row)

    df = pd.DataFrame.from_records(records)
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = "" if col in STR_FIELDS else math.nan
    df = df[COLUMNS]
    for col in NUM_FIELDS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df.attrs["as_of"] = iso(utcnow())
    cache.set(key, df, CACHE_TTL)
    return df.copy()


def _bound(value: Any, field: str, which: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field}.{which} must be a number")
    out = safe_float(value)
    if out is None:
        raise ValueError(f"{field}.{which} must be a number")
    return out


def apply_filters(df: pd.DataFrame, filters: dict | None) -> pd.DataFrame:
    filters = filters or {}
    if not isinstance(filters, dict):
        raise ValueError("filters must be an object")
    out = df

    bands = filters.get("bands") or {}
    if not isinstance(bands, dict):
        raise ValueError("bands must be an object")
    for field, band in bands.items():
        if field not in FIELDS:
            raise ValueError(f"Unknown field: {field}")
        if FIELDS[field]["kind"] == "str":
            raise ValueError(f"Field {field} is not numeric")
        if band is None:
            continue
        if not isinstance(band, dict):
            raise ValueError(f"Band for {field} must be an object")
        lo = _bound(band.get("min"), field, "min")
        hi = _bound(band.get("max"), field, "max")
        if lo is None and hi is None:
            continue
        col = out[field]
        mask = col.notna()
        if lo is not None:
            mask &= col >= lo
        if hi is not None:
            mask &= col <= hi
        out = out[mask]

    sectors = filters.get("sectors") or []
    if not isinstance(sectors, list):
        raise ValueError("sectors must be a list")
    if sectors:
        wanted = {str(s).strip().lower() for s in sectors if str(s).strip()}
        if wanted:
            out = out[out["sector"].fillna("").str.lower().isin(wanted)]

    search = filters.get("search") or ""
    if not isinstance(search, str):
        raise ValueError("search must be a string")
    search = search.strip().lower()
    if search:
        mask = out["symbol"].fillna("").str.lower().str.contains(search, regex=False) | out[
            "name"
        ].fillna("").str.lower().str.contains(search, regex=False)
        out = out[mask]

    sort = filters.get("sort") or "market_cap"
    if sort not in FIELDS:
        raise ValueError(f"Unknown sort field: {sort}")
    desc = filters.get("desc")
    desc = True if desc is None else bool(desc)
    if FIELDS[sort]["kind"] == "str":
        out = out.sort_values(sort, ascending=not desc, na_position="last", key=lambda s: s.fillna("").str.lower())
    else:
        out = out.sort_values(sort, ascending=not desc, na_position="last", kind="mergesort")

    limit = filters.get("limit")
    if limit is None:
        limit = DEFAULT_LIMIT
    try:
        limit = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be an integer") from exc
    limit = max(1, min(MAX_LIMIT, limit))
    return out.head(limit)


def frame_to_rows(df: pd.DataFrame) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cols = [c for c in COLUMNS if c in df.columns]
    for rec in df[cols].to_dict(orient="records"):
        row: dict[str, Any] = {}
        for k, v in rec.items():
            if FIELDS[k]["kind"] == "str":
                row[k] = "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
            else:
                f = safe_float(v)
                row[k] = None if f is None or math.isinf(f) else round(f, 6)
        rows.append(row)
    return rows
