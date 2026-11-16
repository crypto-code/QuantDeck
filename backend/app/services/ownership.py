from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.utils import safe_float, iso, utcnow

log = logging.getLogger(__name__)

# In-process cache: symbol -> (data, timestamp)
_OWNERSHIP_CACHE: dict[str, tuple[dict, float]] = {}
_OWNERSHIP_TTL = 1800  # 30 minutes


def _safe_val(v: Any) -> Any:
    """Convert pandas NA/NaT/NaN to None."""
    try:
        import pandas as pd  # noqa: PLC0415
        if pd.isna(v):
            return None
    except Exception:
        pass
    return v


_MAJOR_HOLDER_LABELS: dict[str, tuple[str, str]] = {
    "insidersPercentHeld": ("Held by insiders", "pct"),
    "institutionsPercentHeld": ("Held by institutions", "pct"),
    "institutionsFloatPercentHeld": ("Institutions % of float", "pct"),
    "institutionsCount": ("Institutions holding", "count"),
}


def _first(row: Any, *keys: str) -> Any:
    """First non-null value among candidate column names (avoids `or` on 0 / NaN)."""
    for key in keys:
        if key in row.index:
            val = _safe_val(row[key])
            if val is not None and val != "":
                return val
    return None


def _fetch_ownership_sync(symbol: str) -> dict:
    import yfinance as yf  # noqa: PLC0415

    ticker = yf.Ticker(symbol)
    result: dict[str, Any] = {
        "symbol": symbol,
        "major_holders": [],
        "institutional": [],
        "insider_transactions": [],
        "as_of": iso(utcnow()),
    }

    # Major holders — yfinance >=0.2.40 returns a single "Value" column indexed by camelCase keys
    try:
        mh = ticker.major_holders
        if mh is not None and not mh.empty:
            rows = []
            if "Value" in mh.columns:
                for key, val in mh["Value"].items():
                    label, kind = _MAJOR_HOLDER_LABELS.get(str(key), (str(key), "pct" if "Percent" in str(key) else "count"))
                    rows.append({"label": label, "value": safe_float(_safe_val(val)), "kind": kind})
            else:  # legacy 2-column layout: value, label
                for i in range(len(mh)):
                    vals = list(mh.iloc[i])
                    if len(vals) >= 2:
                        raw = str(vals[0]).strip()
                        is_pct = raw.endswith("%")
                        num = safe_float(raw.rstrip("%"))
                        rows.append({
                            "label": str(vals[1]),
                            "value": (num / 100 if is_pct and num is not None else num),
                            "kind": "pct" if is_pct else "count",
                        })
            result["major_holders"] = rows
    except Exception as exc:
        log.debug("major_holders failed for %s: %s", symbol, exc)

    # Institutional holders (top 10). pct_out is a fraction (0.08 = 8%).
    try:
        ih = ticker.institutional_holders
        if ih is not None and not ih.empty:
            rows = []
            for _, row in ih.head(10).iterrows():
                date_val = _first(row, "Date Reported", "dateReported")
                pct = _first(row, "pctHeld", "% Out", "pctOut")
                pct_f = safe_float(pct)
                if pct_f is not None and isinstance(pct, str) and pct.strip().endswith("%"):
                    pct_f = pct_f / 100
                rows.append({
                    "holder": str(_first(row, "Holder", "holder") or ""),
                    "shares": safe_float(_first(row, "Shares", "shares")),
                    "pct_out": pct_f,
                    "pct_change": safe_float(_first(row, "pctChange")),
                    "value": safe_float(_first(row, "Value", "value")),
                    "date": str(date_val)[:10] if date_val is not None else None,
                })
            result["institutional"] = rows
    except Exception as exc:
        log.debug("institutional_holders failed for %s: %s", symbol, exc)

    # Insider transactions (last 20)
    try:
        it = ticker.insider_transactions
        if it is not None and not it.empty:
            rows = []
            for _, row in it.head(20).iterrows():
                date_val = _first(row, "Start Date", "startDate", "Date", "date")
                transaction = str(_first(row, "Transaction", "transaction") or "").strip()
                text = str(_first(row, "Text", "text") or "").strip()
                rows.append({
                    "insider": str(_first(row, "Insider", "Insider Trading", "insider", "Name") or ""),
                    "relation": str(_first(row, "Position", "Relationship", "relation") or ""),
                    "date": str(date_val)[:10] if date_val is not None else None,
                    "transaction": transaction or text,
                    "ownership": str(_first(row, "Ownership") or ""),
                    "shares": safe_float(_first(row, "Shares", "#Shares", "shares")),
                    "value": safe_float(_first(row, "Value", "value")),
                })
            result["insider_transactions"] = rows
    except Exception as exc:
        log.debug("insider_transactions failed for %s: %s", symbol, exc)

    if not (result["major_holders"] or result["institutional"] or result["insider_transactions"]):
        result["error"] = "No ownership data available"
    return result


async def get_ownership(symbol: str) -> dict:
    """Fetch institutional, major holders and insider transactions via yfinance."""
    cached = _OWNERSHIP_CACHE.get(symbol)
    if cached is not None:
        data, ts = cached
        if time.time() - ts < _OWNERSHIP_TTL:
            return data

    try:
        data = await asyncio.to_thread(_fetch_ownership_sync, symbol)
    except Exception as exc:
        log.warning("get_ownership failed for %s: %s", symbol, exc)
        data = {
            "symbol": symbol,
            "error": str(exc),
            "major_holders": [],
            "institutional": [],
            "insider_transactions": [],
            "as_of": iso(utcnow()),
        }

    if not data.get("error"):
        _OWNERSHIP_CACHE[symbol] = (data, time.time())
    return data
