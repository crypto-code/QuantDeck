from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.utils import safe_float, iso, utcnow

log = logging.getLogger(__name__)

# In-process cache: symbol -> (data, timestamp)
_OPTIONS_CACHE: dict[str, tuple[dict, float]] = {}
_OPTIONS_TTL = 300  # 5 minutes


def _fetch_options_sync(symbol: str, expiry: str | None = None) -> dict:
    import yfinance as yf  # noqa: PLC0415

    ticker = yf.Ticker(symbol)
    try:
        expiries: list[str] = list(ticker.options or [])
    except Exception as exc:
        log.warning("options expiries failed for %s: %s", symbol, exc)
        return {"symbol": symbol, "error": "No options data available", "expiries": [], "calls": [], "puts": []}

    if not expiries:
        return {"symbol": symbol, "error": "No options expiries found", "expiries": [], "calls": [], "puts": []}

    selected = expiry if expiry and expiry in expiries else expiries[0]

    try:
        chain = ticker.option_chain(selected)
    except Exception as exc:
        log.warning("option_chain failed for %s/%s: %s", symbol, selected, exc)
        return {"symbol": symbol, "error": "Option chain unavailable", "expiry": selected, "expiries": expiries, "calls": [], "puts": [], "spot": None, "as_of": iso(utcnow())}

    def _normalise_df(df) -> list[dict]:
        rows = []
        for _, row in df.iterrows():
            rows.append({
                "strike": safe_float(row.get("strike")),
                "lastPrice": safe_float(row.get("lastPrice")),
                "bid": safe_float(row.get("bid")),
                "ask": safe_float(row.get("ask")),
                "volume": safe_float(row.get("volume")),
                "openInterest": safe_float(row.get("openInterest")),
                "impliedVolatility": safe_float(row.get("impliedVolatility")),
                "inTheMoney": bool(row.get("inTheMoney", False)),
            })
        return rows

    # Get spot price
    spot: float | None = None
    try:
        info = ticker.fast_info
        spot = safe_float(getattr(info, "last_price", None))
    except Exception:
        pass

    return {
        "symbol": symbol,
        "expiry": selected,
        "expiries": expiries,
        "calls": _normalise_df(chain.calls),
        "puts": _normalise_df(chain.puts),
        "spot": spot,
        "as_of": iso(utcnow()),
    }


_RATE_CACHE: dict[str, tuple[float, float]] = {}
_RATE_TTL = 3600
DEFAULT_RATE = 0.04


def _fetch_rate_sync() -> float | None:
    """13-week T-bill yield (^IRX, quoted in percent) as the continuous risk-free proxy."""
    import math

    import yfinance as yf  # noqa: PLC0415

    hist = yf.Ticker("^IRX").history(period="10d")
    if hist is None or hist.empty:
        return None
    pct = safe_float(hist["Close"].dropna().iloc[-1])
    if pct is None or pct < 0 or pct > 25:
        return None
    return math.log1p(pct / 100.0)


async def risk_free_rate() -> tuple[float, str]:
    cached = _RATE_CACHE.get("irx")
    if cached and time.time() - cached[1] < _RATE_TTL:
        return cached[0], "^IRX"
    try:
        rate = await asyncio.to_thread(_fetch_rate_sync)
    except Exception as exc:
        log.debug("risk-free rate fetch failed: %s", exc)
        rate = None
    if rate is None:
        return DEFAULT_RATE, "default"
    _RATE_CACHE["irx"] = (rate, time.time())
    return rate, "^IRX"


def _enrich(data: dict, rate: float, rate_source: str, q: float) -> dict:
    from app.services.options_math import enrich_chain

    if data.get("error") or not data.get("expiry"):
        return data
    try:
        out = enrich_chain(data, rate=rate, q=q)
    except Exception as exc:  # never lose the raw chain because greeks failed
        log.warning("greeks enrichment failed for %s: %s", data.get("symbol"), exc)
        return data
    out["rate_source"] = rate_source
    return out


async def get_options(symbol: str, expiry: str | None = None, dividend_yield: float | None = None) -> dict:
    """Fetch nearest (or requested) expiry option chain via yfinance, with BSM greeks."""
    cache_key = f"{symbol}:{expiry or ''}"
    cached = _OPTIONS_CACHE.get(cache_key)
    if cached is not None:
        data, ts = cached
        if time.time() - ts < _OPTIONS_TTL:
            return data

    try:
        data = await asyncio.to_thread(_fetch_options_sync, symbol, expiry)
    except Exception as exc:
        log.warning("get_options failed for %s: %s", symbol, exc)
        data = {"symbol": symbol, "error": str(exc), "expiries": [], "calls": [], "puts": []}

    data.setdefault("source", "yfinance")
    data.setdefault("delayed", True)
    rate, rate_source = await risk_free_rate()
    q = dividend_yield if dividend_yield is not None and 0 <= dividend_yield < 0.5 else 0.0
    data = _enrich(data, rate, rate_source, q)
    if not data.get("error"):
        _OPTIONS_CACHE[cache_key] = (data, time.time())
    return data
