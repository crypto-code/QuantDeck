"""Pure option-math helpers: Black-Scholes-Merton pricing, greeks, implied vol,
unusual-activity flags and chain enrichment. No I/O."""

from __future__ import annotations

import copy
import math
from datetime import datetime, timezone
from statistics import mean, pstdev
from typing import Any
from zoneinfo import ZoneInfo

from scipy.optimize import brentq

_NY = ZoneInfo("America/New_York")
_IV_LO, _IV_HI = 1e-4, 5.0
_GREEK_KEYS = ("delta", "gamma", "vega", "theta", "rho")


def _num(x: Any) -> float | None:
    """Coerce to a finite float, else None."""
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _norm_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _valid(spot, strike, t_years, rate, vol, kind, q) -> tuple | None:
    vals = [_num(v) for v in (spot, strike, t_years, rate, vol, q)]
    if any(v is None for v in vals) or kind not in ("call", "put"):
        return None
    s, k, t, r, v, qq = vals
    if s <= 0 or k <= 0 or t <= 0 or v <= 0:
        return None
    return s, k, t, r, v, qq


def _d1d2(s, k, t, r, v, q):
    sqt = v * math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * v * v) * t) / sqt
    return d1, d1 - sqt


def bs_price(spot, strike, t_years, rate, vol, kind, q=0.0) -> float:
    """Black-Scholes-Merton price with continuous dividend yield q.

    Returns NaN-free float; for degenerate inputs falls back to discounted
    intrinsic value when computable, raising ValueError otherwise.
    """
    if kind not in ("call", "put"):
        raise ValueError(f"kind must be 'call' or 'put', got {kind!r}")
    p = _valid(spot, strike, t_years, rate, vol, kind, q)
    if p is None:
        s, k, t, r, qq = (_num(v) for v in (spot, strike, t_years, rate, q))
        if None in (s, k, t, r, qq) or s <= 0 or k <= 0:
            raise ValueError("invalid inputs to bs_price")
        t = max(t, 0.0)
        fwd_s, disc_k = s * math.exp(-qq * t), k * math.exp(-r * t)
        return max(fwd_s - disc_k, 0.0) if kind == "call" else max(disc_k - fwd_s, 0.0)
    s, k, t, r, v, qq = p
    d1, d2 = _d1d2(s, k, t, r, v, qq)
    dq, dr = math.exp(-qq * t), math.exp(-r * t)
    if kind == "call":
        return s * dq * _norm_cdf(d1) - k * dr * _norm_cdf(d2)
    return k * dr * _norm_cdf(-d2) - s * dq * _norm_cdf(-d1)


def bs_greeks(spot, strike, t_years, rate, vol, kind, q=0.0) -> dict:
    """delta, gamma, vega (per 0.01 vol), theta (per calendar day), rho (per 1% rate)."""
    p = _valid(spot, strike, t_years, rate, vol, kind, q)
    if p is None:
        return {k: None for k in _GREEK_KEYS}
    s, k, t, r, v, qq = p
    try:
        d1, d2 = _d1d2(s, k, t, r, v, qq)
        dq, dr = math.exp(-qq * t), math.exp(-r * t)
        pdf1 = _norm_pdf(d1)
        sqt = math.sqrt(t)
        gamma = dq * pdf1 / (s * v * sqt)
        vega = s * dq * pdf1 * sqt / 100.0
        common = -s * dq * pdf1 * v / (2.0 * sqt)
        if kind == "call":
            delta = dq * _norm_cdf(d1)
            theta = common - r * k * dr * _norm_cdf(d2) + qq * s * dq * _norm_cdf(d1)
            rho = k * t * dr * _norm_cdf(d2) / 100.0
        else:
            delta = -dq * _norm_cdf(-d1)
            theta = common + r * k * dr * _norm_cdf(-d2) - qq * s * dq * _norm_cdf(-d1)
            rho = -k * t * dr * _norm_cdf(-d2) / 100.0
        theta /= 365.0
    except (ValueError, OverflowError, ZeroDivisionError):
        return {k: None for k in _GREEK_KEYS}
    out = {}
    for name, val in zip(_GREEK_KEYS, (delta, gamma, vega, theta, rho)):
        out[name] = round(val, 6) if math.isfinite(val) else None
    return out


def implied_vol(price, spot, strike, t_years, rate, kind, q=0.0) -> float | None:
    """Solve BSM implied vol via Brent on [1e-4, 5.0]; None if no valid root."""
    pr = _num(price)
    p = _valid(spot, strike, t_years, rate, 0.2, kind, q)
    if pr is None or p is None:
        return None
    s, k, t, r, _, qq = p
    fwd_s, disc_k = s * math.exp(-qq * t), k * math.exp(-r * t)
    if kind == "call":
        lower, upper = max(fwd_s - disc_k, 0.0), fwd_s
    else:
        lower, upper = max(disc_k - fwd_s, 0.0), disc_k
    if not (lower <= pr < upper):
        return None

    def f(v: float) -> float:
        return bs_price(s, k, t, r, v, kind, qq) - pr

    try:
        flo, fhi = f(_IV_LO), f(_IV_HI)
        if flo == 0:
            return _IV_LO
        if fhi == 0:
            return _IV_HI
        if flo * fhi > 0:
            return None
        iv = brentq(f, _IV_LO, _IV_HI, xtol=1e-12, rtol=1e-12, maxiter=200)
    except (ValueError, RuntimeError, OverflowError):
        return None
    return float(iv) if math.isfinite(iv) else None


def year_fraction(expiry: str, now: datetime | None = None) -> float:
    """Years (ACT/365) until 16:00 America/New_York on expiry; floored at 0."""
    d = datetime.strptime(expiry[:10], "%Y-%m-%d")
    exp_dt = datetime(d.year, d.month, d.day, 16, 0, tzinfo=_NY)
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    secs = (exp_dt - now).total_seconds()
    return max(secs / (365.0 * 86400.0), 0.0)


def unusual_flags(contracts: list[dict]) -> list[bool]:
    """Flag (vol/OI > 1.5 and vol >= 500) OR volume z-score > 3 (needs >= 5 volumes)."""
    vols = [_num((c or {}).get("volume")) for c in contracts]
    present = [v for v in vols if v is not None]
    mu = sd = None
    if len(present) >= 5:
        mu, sd = mean(present), pstdev(present)
    flags: list[bool] = []
    for c, vol in zip(contracts, vols):
        flag = False
        if vol is not None:
            oi = _num((c or {}).get("openInterest"))
            if oi is not None and oi > 0 and vol >= 500 and vol / oi > 1.5:
                flag = True
            if not flag and sd and sd > 0 and (vol - mu) / sd > 3:
                flag = True
        flags.append(flag)
    return flags


def _mid(c: dict) -> float | None:
    bid, ask = _num(c.get("bid")), _num(c.get("ask"))
    if bid is not None and ask is not None and bid > 0 and ask > 0:
        return (bid + ask) / 2.0
    last = _num(c.get("lastPrice"))
    return last if last is not None and last > 0 else None


def _sanitize(x: Any) -> Any:
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _sanitize(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_sanitize(v) for v in x]
    return x


def enrich_chain(chain: dict, rate: float, q: float = 0.0, now=None) -> dict:
    """Return a copy of chain with greeks, iv_source and unusual flags per contract."""
    out = _sanitize(copy.deepcopy(chain or {}))
    spot = _num(out.get("spot"))
    r = _num(rate)
    qq = _num(q) if _num(q) is not None else 0.0
    try:
        t = year_fraction(str(out.get("expiry")), now)
    except (ValueError, TypeError):
        t = None
    out["rate"] = r
    out["dividend_yield"] = qq

    for side, kind in (("calls", "call"), ("puts", "put")):
        rows = out.get(side)
        if not isinstance(rows, list):
            out[side] = []
            continue
        rows = [row if isinstance(row, dict) else {} for row in rows]
        out[side] = rows
        try:
            flags = unusual_flags(rows)
        except Exception:
            flags = [False] * len(rows)
        for row, flag in zip(rows, flags):
            greeks = {k: None for k in _GREEK_KEYS}
            source = None
            try:
                strike = _num(row.get("strike"))
                iv = _num(row.get("impliedVolatility"))
                if iv is not None and iv > 0.01:
                    source = "yfinance"
                else:
                    iv = None
                    mid = _mid(row)
                    if None not in (mid, spot, strike, t, r):
                        iv = implied_vol(mid, spot, strike, t, r, kind, qq)
                        if iv is not None:
                            source = "solved"
                if iv is not None:
                    greeks = bs_greeks(spot, strike, t, r, iv, kind, qq)
                    if all(v is None for v in greeks.values()):
                        source = None
            except Exception:
                greeks = {k: None for k in _GREEK_KEYS}
                source = None
            row.update(greeks)
            row["iv_source"] = source
            row["unusual"] = bool(flag)
    return out
