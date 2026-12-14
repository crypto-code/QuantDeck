"""Portfolio risk analytics: pure functions over pandas (no DB / network).

Conventions
-----------
* ``returns``: DataFrame of *daily simple returns*, index = dates, columns = symbols.
* ``weights_dollar``: Series (or mapping) symbol -> dollar position (market value).
* All public outputs are JSON-safe: floats rounded, NaN/inf -> None.
* Empty / degenerate inputs return empty structures and never raise.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import norm

try:  # pragma: no cover - import guard
    from sklearn.covariance import LedoitWolf
except Exception:  # pragma: no cover
    LedoitWolf = None  # type: ignore[assignment]

MIN_LW_ROWS = 30

HISTORICAL_WINDOWS: list[tuple[str, str, str]] = [
    ("COVID crash (2020-02-19->2020-03-23)", "2020-02-19", "2020-03-23"),
    ("2022 bear (2022-01-03->2022-10-12)", "2022-01-03", "2022-10-12"),
]
_WINDOW_TOLERANCE_DAYS = 7


# --------------------------------------------------------------------------- helpers
def _f(x: Any, nd: int = 6) -> float | None:
    """Round to float, NaN/inf/None -> None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return round(v, nd)


def _weights(weights_dollar: Any) -> pd.Series:
    if weights_dollar is None:
        return pd.Series(dtype=float)
    if isinstance(weights_dollar, Mapping):
        weights_dollar = pd.Series(dict(weights_dollar), dtype=float)
    s = pd.Series(weights_dollar, dtype=float)
    s = s[np.isfinite(s.values)] if len(s) else s
    s.index = s.index.astype(str)
    return s.groupby(level=0).sum() if len(s) else s


def _clean_returns(returns: pd.DataFrame | None) -> pd.DataFrame:
    if returns is None or not isinstance(returns, pd.DataFrame) or returns.empty:
        return pd.DataFrame()
    r = returns.apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    r.columns = [str(c) for c in r.columns]
    return r.dropna(axis=1, how="all")


def _align(w: pd.Series, cols: Any) -> pd.Series:
    cols = [c for c in cols if c in w.index]
    return w.reindex(cols).fillna(0.0)


def _portfolio_pnl(w: pd.Series, returns: pd.DataFrame) -> pd.Series:
    """Dollar P&L series over rows where all held symbols have data."""
    r = _clean_returns(returns)
    if r.empty or w.empty:
        return pd.Series(dtype=float)
    wa = _align(w, r.columns)
    wa = wa[wa != 0]
    if wa.empty:
        return pd.Series(dtype=float)
    sub = r[wa.index].dropna()
    if sub.empty:
        return pd.Series(dtype=float)
    return sub.mul(wa, axis=1).sum(axis=1)


# --------------------------------------------------------------------------- covariance
def shrunk_cov(returns: pd.DataFrame) -> pd.DataFrame:
    """Ledoit-Wolf shrunk daily covariance (columns = symbols).

    Drops all-NaN columns and uses complete rows. With fewer than 30 complete rows
    falls back to the pairwise-complete sample covariance.
    """
    r = _clean_returns(returns)
    if r.empty:
        return pd.DataFrame()
    complete = r.dropna()
    if len(complete) >= MIN_LW_ROWS:
        x = complete.values
        if LedoitWolf is not None:
            cov = LedoitWolf().fit(x).covariance_
        else:  # manual LW toward scaled identity
            cov = _ledoit_wolf_manual(x)
        return pd.DataFrame(cov, index=r.columns, columns=r.columns)
    return r.cov(min_periods=2)


def _ledoit_wolf_manual(x: np.ndarray) -> np.ndarray:
    n, p = x.shape
    xc = x - x.mean(axis=0)
    s = xc.T @ xc / n
    mu = np.trace(s) / p
    target = mu * np.eye(p)
    d2 = np.sum((s - target) ** 2)
    b2 = sum(np.sum((np.outer(row, row) - s) ** 2) for row in xc) / n**2
    b2 = min(b2, d2)
    delta = b2 / d2 if d2 > 0 else 0.0
    return delta * target + (1 - delta) * s


# --------------------------------------------------------------------------- VaR / ES
def _port_sigma(w: pd.Series, cov: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame, float]:
    if w.empty or cov is None or cov.empty:
        return pd.Series(dtype=float), pd.DataFrame(), float("nan")
    cov = cov.copy()
    cov.index = [str(c) for c in cov.index]
    cov.columns = [str(c) for c in cov.columns]
    wa = _align(w, cov.columns)
    if wa.empty:
        return wa, pd.DataFrame(), float("nan")
    c = cov.loc[wa.index, wa.index].fillna(0.0)
    var = float(wa.values @ c.values @ wa.values)
    return wa, c, math.sqrt(var) if var > 0 else 0.0


def parametric_var_es(weights_dollar: Any, cov: pd.DataFrame, conf: float = 0.95,
                      horizon_days: int = 1) -> dict:
    """Normal (zero-mean) VaR / ES as positive dollar losses."""
    w = _weights(weights_dollar)
    _, _, sigma = _port_sigma(w, cov)
    if not math.isfinite(sigma):
        return {"var": None, "es": None, "sigma": None, "conf": conf, "horizon_days": horizon_days}
    sigma_h = sigma * math.sqrt(max(horizon_days, 1))
    z = float(norm.ppf(conf))
    return {
        "var": _f(z * sigma_h, 4),
        "es": _f(sigma_h * norm.pdf(z) / (1 - conf), 4),
        "sigma": _f(sigma_h, 4),
        "conf": conf,
        "horizon_days": horizon_days,
    }


def historical_var_es(weights_dollar: Any, returns: pd.DataFrame, conf: float = 0.95) -> dict:
    """Historical-simulation 1-day VaR / ES from the portfolio P&L of complete rows."""
    pnl = _portfolio_pnl(_weights(weights_dollar), returns)
    if pnl.empty:
        return {"var": None, "es": None, "n_obs": 0, "conf": conf}
    q = float(np.quantile(pnl.values, 1 - conf))
    tail = pnl[pnl <= q]
    es = -float(tail.mean()) if len(tail) else -q
    return {"var": _f(-q, 4), "es": _f(es, 4), "n_obs": int(len(pnl)), "conf": conf}


# --------------------------------------------------------------------------- correlation
def correlation_matrix(returns: pd.DataFrame) -> dict:
    r = _clean_returns(returns)
    if r.empty:
        return {"symbols": [], "matrix": []}
    c = r.corr(min_periods=2)
    syms = list(c.columns)
    return {"symbols": syms, "matrix": [[_f(v, 4) for v in row] for row in c.values]}


# --------------------------------------------------------------------------- drawdown
def drawdown_series(weights_dollar: Any, returns: pd.DataFrame) -> dict:
    """Constant-weight portfolio value index (starts at 1.0) and drawdowns.

    The first complete row is the base date (value 1.0); returns from subsequent rows
    are compounded. Missing returns for a held symbol on a row are treated as 0.
    """
    w = _weights(weights_dollar)
    r = _clean_returns(returns)
    empty = {"series": [], "max_drawdown": None}
    if w.empty or r.empty:
        return empty
    wa = _align(w, r.columns)
    total = float(wa.sum())
    if wa.empty or total == 0 or not math.isfinite(total):
        return empty
    wn = wa / total
    sub = r[wa.index].dropna(how="all")
    if sub.empty:
        return empty
    port = sub.fillna(0.0).mul(wn, axis=1).sum(axis=1)
    port.iloc[0] = 0.0  # base date
    value = (1.0 + port).cumprod()
    dd = value / value.cummax() - 1.0
    series = [
        {"date": _date_str(d), "value": _f(v, 6), "drawdown": _f(x, 6)}
        for d, v, x in zip(value.index, value.values, dd.values)
    ]
    return {"series": series, "max_drawdown": _f(dd.min(), 6)}


def _date_str(d: Any) -> str:
    try:
        return pd.Timestamp(d).date().isoformat()
    except Exception:
        return str(d)


# --------------------------------------------------------------------------- attribution
def risk_attribution(weights_dollar: Any, cov: pd.DataFrame) -> list[dict]:
    """Euler risk decomposition: component_i = w_i (Σw)_i / σ; Σ components = σ ($)."""
    w = _weights(weights_dollar)
    wa, c, sigma = _port_sigma(w, cov)
    if wa.empty or not math.isfinite(sigma):
        return []
    total = float(wa.abs().sum()) or float("nan")
    if sigma > 0:
        marginal = (c.values @ wa.values) / sigma
    else:
        marginal = np.zeros(len(wa))
    component = wa.values * marginal
    out = []
    for i, sym in enumerate(wa.index):
        out.append({
            "symbol": sym,
            "weight": _f(wa.iloc[i] / total, 6),
            "marginal": _f(marginal[i], 6),
            "component": _f(component[i], 4),
            "pct_of_risk": _f(component[i] / sigma * 100 if sigma > 0 else 0.0, 4),
        })
    return out


def return_attribution(weights_dollar: Any, returns: pd.DataFrame, days: int) -> list[dict]:
    """Buy-and-hold contribution over the last ``days`` rows.

    return_i = Π(1+r_i) - 1 (NaN days treated as 0), weight_i = start weight
    (w_i / Σw), contribution_i = weight_i * return_i. Contributions sum to the
    portfolio's simple return over the window.
    """
    w = _weights(weights_dollar)
    r = _clean_returns(returns)
    if w.empty or r.empty or not days or days <= 0:
        return []
    wa = _align(w, r.columns)
    total = float(wa.sum())
    if wa.empty or total == 0 or not math.isfinite(total):
        return []
    win = r[wa.index].tail(int(days)).fillna(0.0)
    cum = (1.0 + win).prod() - 1.0
    out = []
    for sym in wa.index:
        wt = wa[sym] / total
        out.append({
            "symbol": sym,
            "weight": _f(wt, 6),
            "return": _f(cum[sym], 6),
            "contribution": _f(wt * cum[sym], 6),
        })
    return out


# --------------------------------------------------------------------------- scenarios
def _scenario(name: str, kind: str, pnl: float, gross: float, detail: str) -> dict:
    return {
        "name": name,
        "kind": kind,
        "pnl": _f(pnl, 2),
        "pnl_pct": _f(pnl / gross * 100, 4) if gross else None,
        "detail": detail,
    }


def _beta(betas: Mapping | None, sym: str) -> float:
    b = (betas or {}).get(sym)
    try:
        b = float(b)
    except (TypeError, ValueError):
        return 1.0
    return b if math.isfinite(b) else 1.0


def _window_return(series: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> float | None:
    s = series.dropna()
    s = s[(s.index >= start) & (s.index <= end)]
    if len(s) < 2:
        return None
    if (s.index[0] - start).days > _WINDOW_TOLERANCE_DAYS or (end - s.index[-1]).days > _WINDOW_TOLERANCE_DAYS:
        return None
    p0, p1 = float(s.iloc[0]), float(s.iloc[-1])
    if p0 <= 0 or not math.isfinite(p0) or not math.isfinite(p1):
        return None
    return p1 / p0 - 1.0


def scenarios(weights_dollar: Any, betas: Mapping[str, float | None] | None,
              sectors: Mapping[str, str] | None, returns: pd.DataFrame | None,
              rate_betas: Mapping[str, float | None] | None = None,
              history: pd.DataFrame | None = None) -> list[dict]:
    """Stress scenarios. ``returns`` is accepted for API symmetry (currently unused)."""
    w = _weights(weights_dollar)
    w = w[w != 0]
    if w.empty:
        return []
    gross = float(w.abs().sum())
    out: list[dict] = []

    # Market beta shocks
    missing_beta = [s for s in w.index if _beta(betas, s) == 1.0 and (betas or {}).get(s) is None]
    note = f"; beta=1.0 assumed for {', '.join(missing_beta)}" if missing_beta else ""
    for shock, name in ((-0.10, "Market -10%"), (0.10, "Market +10%")):
        pnl = sum(float(w[s]) * _beta(betas, s) * shock for s in w.index)
        out.append(_scenario(name, "beta", pnl, gross, f"Beta-scaled {shock:+.0%} market move{note}"))

    # Largest sector shock
    sec = pd.Series({s: (sectors or {}).get(s) or "Unknown" for s in w.index})
    exposure = w.groupby(sec).sum()
    if len(exposure):
        top = exposure.abs().idxmax()
        pnl = -0.15 * float(exposure[top])
        out.append(_scenario("Largest sector -15%", "sector", pnl, gross,
                             f"{top} (${float(exposure[top]):,.0f} exposure) drops 15%"))

    # Rates +100bp
    if rate_betas is not None:
        pnl, missing = 0.0, []
        for s in w.index:
            rb = rate_betas.get(s)
            try:
                rb = float(rb)
            except (TypeError, ValueError):
                rb = float("nan")
            if not math.isfinite(rb):
                missing.append(s)
                continue
            pnl += float(w[s]) * rb * 1.0
        detail = "10y yield +1.00pp via per-symbol rate sensitivity"
        if missing:
            detail += f"; no rate beta (0 assumed) for {', '.join(missing)}"
        out.append(_scenario("Rates +100bp", "rates", pnl, gross, detail))

    # Historical replays
    if history is not None and isinstance(history, pd.DataFrame) and not history.empty:
        h = history.copy()
        try:
            h.index = pd.to_datetime(h.index)
            if getattr(h.index, "tz", None) is not None:
                h.index = h.index.tz_localize(None)
        except Exception:
            h = pd.DataFrame()
        if not h.empty:
            h.columns = [str(c) for c in h.columns]
            h = h.sort_index().apply(pd.to_numeric, errors="coerce")
            for name, s0, s1 in HISTORICAL_WINDOWS:
                start, end = pd.Timestamp(s0), pd.Timestamp(s1)
                if (h.index.min() - start).days > _WINDOW_TOLERANCE_DAYS or \
                        (end - h.index.max()).days > _WINDOW_TOLERANCE_DAYS:
                    continue
                spy = _window_return(h["SPY"], start, end) if "SPY" in h.columns else None
                pnl, proxied, skipped, used = 0.0, [], [], 0
                for s in w.index:
                    ret = _window_return(h[s], start, end) if s in h.columns else None
                    if ret is None and spy is not None:
                        ret = _beta(betas, s) * spy
                        proxied.append(s)
                    if ret is None:
                        skipped.append(s)
                        continue
                    pnl += float(w[s]) * ret
                    used += 1
                if used == 0:
                    continue
                parts = ["Replay of actual price moves"]
                if spy is not None:
                    parts.append(f"SPY {spy:+.1%}")
                if proxied:
                    parts.append(f"betaxSPY proxy for {', '.join(proxied)}")
                if skipped:
                    parts.append(f"skipped (no history) {', '.join(skipped)}")
                out.append(_scenario(name, "historical", pnl, gross, "; ".join(parts)))
    return out


# --------------------------------------------------------------------------- report
def portfolio_risk_report(weights_dollar: Any, returns: pd.DataFrame | None,
                          betas: Mapping[str, float | None] | None = None,
                          sectors: Mapping[str, str] | None = None,
                          rate_betas: Mapping[str, float | None] | None = None,
                          history: pd.DataFrame | None = None,
                          conf: float = 0.95, horizon_days: int = 1,
                          attribution_days: int = 21) -> dict:
    """Compose all analytics into one JSON-safe dict.

    Args:
        weights_dollar: symbol -> dollar market value (Series or mapping).
        returns: daily simple returns (index dates, columns symbols).
        betas / sectors / rate_betas: per-symbol inputs for scenarios.
        history: daily closes (index dates) for historical replays.
        conf, horizon_days: VaR/ES parameters (parametric scales by sqrt(horizon)).
        attribution_days: lookback rows for return attribution.

    Returns keys: total_value, gross_exposure, n_obs, parametric, historical,
    correlation, drawdown, risk_attribution, return_attribution, scenarios.
    """
    try:
        w = _weights(weights_dollar)
        r = _clean_returns(returns)
        cov = shrunk_cov(r)
        return {
            "total_value": _f(w.sum(), 2) if len(w) else 0.0,
            "gross_exposure": _f(w.abs().sum(), 2) if len(w) else 0.0,
            "n_obs": int(len(r.dropna())) if not r.empty else 0,
            "conf": conf,
            "horizon_days": horizon_days,
            "parametric": parametric_var_es(w, cov, conf, horizon_days),
            "historical": historical_var_es(w, r, conf),
            "correlation": correlation_matrix(r[[c for c in r.columns if c in w.index]] if not r.empty else r),
            "drawdown": drawdown_series(w, r),
            "risk_attribution": risk_attribution(w, cov),
            "return_attribution": return_attribution(w, r, attribution_days),
            "scenarios": scenarios(w, betas, sectors, r, rate_betas, history),
        }
    except Exception as exc:  # never raise to callers
        return {"error": str(exc), "parametric": {}, "historical": {}, "correlation": {"symbols": [], "matrix": []},
                "drawdown": {"series": [], "max_drawdown": None}, "risk_attribution": [],
                "return_attribution": [], "scenarios": []}
