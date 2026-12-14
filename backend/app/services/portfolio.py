from __future__ import annotations

import asyncio

import logging
import math
from typing import Any

import pandas as pd
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Bar, FundamentalSnapshot, MacroObservation, Portfolio, PortfolioPosition, Ticker
from app.services import bars as bars_service
from app.services import risk
from app.services import quotes as quotes_service
from app.services.cache import cache
from app.services.fundamental_schema import derive_metrics
from app.utils import iso, safe_float, utcnow

log = logging.getLogger(__name__)


_MARKET_TTL = 60.0  # seconds; positions/summary both poll every minute


class PortfolioNotFound(LookupError):
    pass


# -- portfolios --------------------------------------------------------------

_DEFAULT_LOCKS: dict[int, asyncio.Lock] = {}


async def _first_portfolio(session: AsyncSession, user_id: int) -> Portfolio | None:
    return (
        await session.execute(select(Portfolio).where(Portfolio.user_id == user_id).order_by(Portfolio.id).limit(1))
    ).scalar_one_or_none()


async def ensure_default_portfolio(session: AsyncSession, user_id: int) -> Portfolio:
    """First portfolio for the user (creating "Main"); adopts legacy positions with no portfolio.

    The page fires several portfolio requests at once on first load, so creation is
    serialized per user and re-checked under the lock (otherwise each request made a "Main").
    """
    first = await _first_portfolio(session, user_id)
    if first is None:
        lock = _DEFAULT_LOCKS.setdefault(user_id, asyncio.Lock())
        async with lock:
            first = await _first_portfolio(session, user_id)
            if first is None:
                first = Portfolio(user_id=user_id, name="Main")
                session.add(first)
                await session.commit()
                await session.refresh(first)
    orphans = await session.execute(
        update(PortfolioPosition)
        .where(PortfolioPosition.user_id == user_id, PortfolioPosition.portfolio_id.is_(None))
        .values(portfolio_id=first.id)
    )
    if orphans.rowcount:
        await session.commit()
        await session.refresh(first)
    return first


async def resolve_portfolio(session: AsyncSession, user_id: int, portfolio_id: int | None) -> Portfolio:
    default = await ensure_default_portfolio(session, user_id)
    if portfolio_id is None or portfolio_id == default.id:
        return default
    pf = await session.get(Portfolio, portfolio_id)
    if pf is None or pf.user_id != user_id:
        raise PortfolioNotFound(portfolio_id)
    return pf


async def list_portfolios(session: AsyncSession, user_id: int) -> list[dict]:
    await ensure_default_portfolio(session, user_id)
    from sqlalchemy import func

    counts = dict(
        (
            await session.execute(
                select(PortfolioPosition.portfolio_id, func.count())
                .where(PortfolioPosition.user_id == user_id)
                .group_by(PortfolioPosition.portfolio_id)
            )
        ).all()
    )
    rows = (await session.execute(select(Portfolio).where(Portfolio.user_id == user_id).order_by(Portfolio.id))).scalars()
    return [
        {"id": p.id, "name": p.name, "positions": int(counts.get(p.id, 0)), "created_at": iso(p.created_at)}
        for p in rows
    ]


async def create_portfolio(session: AsyncSession, user_id: int, name: str) -> Portfolio:
    await ensure_default_portfolio(session, user_id)
    pf = Portfolio(user_id=user_id, name=name)
    session.add(pf)
    await session.commit()
    await session.refresh(pf)
    return pf


async def rename_portfolio(session: AsyncSession, user_id: int, portfolio_id: int, name: str) -> Portfolio:
    pf = await resolve_portfolio(session, user_id, portfolio_id)
    pf.name = name
    session.add(pf)
    await session.commit()
    await session.refresh(pf)
    return pf


async def delete_portfolio(session: AsyncSession, user_id: int, portfolio_id: int) -> None:
    """Delete a portfolio and its positions. The user's last portfolio cannot be deleted."""
    pf = await resolve_portfolio(session, user_id, portfolio_id)
    n = len(await list_portfolios(session, user_id))
    if n <= 1:
        raise ValueError("Cannot delete your only portfolio")
    await session.execute(
        delete(PortfolioPosition).where(PortfolioPosition.user_id == user_id, PortfolioPosition.portfolio_id == pf.id)
    )
    await session.delete(pf)
    await session.commit()


async def _daily_returns(session: AsyncSession, symbol: str, days: int = 260) -> pd.Series:
    """Daily simple returns from the local bar store (fills it from yfinance if empty)."""
    frame = await bars_service.load_daily_frame(session, symbol, years=2)
    if len(frame) < 30:
        try:
            await bars_service.ensure_daily_bars(session, symbol, years=2)
            frame = await bars_service.load_daily_frame(session, symbol, years=2)
        except Exception as exc:  # network failures must not break the page
            log.debug("bar backfill failed for %s: %s", symbol, exc)
    if frame.empty:
        return pd.Series(dtype=float)
    closes = frame["close"].astype(float).tail(days + 1)
    return closes.pct_change().dropna()


async def _market_data(session: AsyncSession, symbols: list[str]) -> dict[str, dict[str, float | None]]:
    """price / beta / daily_vol per symbol, cached for _MARKET_TTL seconds.

    price  - live quote hub (Finnhub -> Alpaca -> cached daily close)
    beta   - fundamentals snapshot; falls back to 1y regression vs SPY on local bars
    vol    - stdev of the last ~3 months of daily returns from local bars
    """
    out: dict[str, dict[str, float | None]] = {}
    missing = []
    for sym in symbols:
        hit = cache.get(f"portfolio:mkt:{sym}")
        if hit is not None:
            out[sym] = hit
        else:
            missing.append(sym)
    if not missing:
        return out

    quotes = await quotes_service.get_quotes(session, missing)
    snaps = {
        s.symbol: s
        for s in (
            await session.execute(select(FundamentalSnapshot).where(FundamentalSnapshot.symbol.in_(missing)))
        ).scalars()
    }
    spy: pd.Series | None = None
    for sym in missing:
        price = safe_float((quotes.get(sym) or {}).get("price"))
        rets = await _daily_returns(session, sym)
        daily_vol = float(rets.tail(63).std()) if len(rets) >= 10 else None
        if price is None and len(rets):
            frame = await bars_service.load_daily_frame(session, sym, years=1)
            price = safe_float(frame["close"].iloc[-1]) if not frame.empty else None
        beta = None
        snap = snaps.get(sym)
        if snap is not None:
            beta = safe_float(derive_metrics(dict(snap.payload_json or {})).get("beta"))
        if beta is None and len(rets) >= 60:
            if spy is None:
                spy = await _daily_returns(session, "SPY")
            joined = pd.concat([rets, spy], axis=1, join="inner").dropna()
            if len(joined) >= 60 and joined.iloc[:, 1].var() > 0:
                beta = float(joined.iloc[:, 0].cov(joined.iloc[:, 1]) / joined.iloc[:, 1].var())
        data = {"price": price, "beta": beta, "daily_vol": daily_vol}
        if price is not None:
            cache.set(f"portfolio:mkt:{sym}", data, ttl=_MARKET_TTL)
        out[sym] = data
    return out


def _enrich_position(pos: PortfolioPosition, mkt: dict[str, float | None]) -> dict:
    price, beta, daily_vol = mkt.get("price"), mkt.get("beta"), mkt.get("daily_vol")
    cost_total = pos.shares * pos.cost_basis
    market_value = price * pos.shares if price is not None else None
    pnl_dollar = market_value - cost_total if market_value is not None else None
    pnl_pct = (pnl_dollar / cost_total * 100) if pnl_dollar is not None and cost_total else None
    beta_adj = market_value * beta if market_value is not None and beta is not None else None

    def r(v: float | None, n: int) -> float | None:
        return round(v, n) if v is not None else None

    return {
        "id": pos.id,
        "symbol": pos.symbol,
        "shares": pos.shares,
        "cost_basis": pos.cost_basis,
        "cost_total": round(cost_total, 2),
        "current_price": r(price, 4),
        "market_value": r(market_value, 2),
        "pnl_dollar": r(pnl_dollar, 2),
        "pnl_pct": r(pnl_pct, 4),
        "beta": r(beta, 4),
        "daily_vol": r(daily_vol, 6),
        "beta_adj_exposure": r(beta_adj, 2),
        "opened_at": iso(pos.opened_at),
        "notes": pos.notes,
        "updated_at": iso(pos.updated_at),
    }


async def _position_rows(session: AsyncSession, user_id: int, portfolio_id: int | None) -> list[PortfolioPosition]:
    pid = (await resolve_portfolio(session, user_id, portfolio_id)).id
    return list(
        (
            await session.execute(
                select(PortfolioPosition)
                .where(PortfolioPosition.user_id == user_id, PortfolioPosition.portfolio_id == pid)
                .order_by(PortfolioPosition.id)
            )
        ).scalars()
    )


async def list_positions(session: AsyncSession, user_id: int, portfolio_id: int | None = None) -> list[dict]:
    """Return positions with current price, market value, P&L, weight, beta-adjusted exposure."""
    rows = await _position_rows(session, user_id, portfolio_id)
    if not rows:
        return []

    mkt = await _market_data(session, sorted({pos.symbol for pos in rows}))
    enriched_list = [_enrich_position(pos, mkt.get(pos.symbol, {})) for pos in rows]

    # Compute portfolio weights
    total_mv = sum(e["market_value"] or 0 for e in enriched_list)
    for item in enriched_list:
        mv = item.get("market_value")
        item["weight_pct"] = round(mv / total_mv * 100, 4) if mv is not None and total_mv > 0 else None

    return enriched_list


async def add_position(
    session: AsyncSession,
    user_id: int,
    symbol: str,
    shares: float,
    cost_basis: float,
    notes: str = "",
    portfolio_id: int | None = None,
    commit: bool = True,
) -> PortfolioPosition:
    now = utcnow()
    pid = (await resolve_portfolio(session, user_id, portfolio_id)).id
    pos = PortfolioPosition(
        user_id=user_id,
        portfolio_id=pid,
        symbol=symbol.upper(),
        shares=shares,
        cost_basis=cost_basis,
        notes=notes,
        opened_at=now,
        updated_at=now,
    )
    session.add(pos)
    if commit:
        await session.commit()
        await session.refresh(pos)
    return pos


async def update_position(
    session: AsyncSession,
    user_id: int,
    position_id: int,
    **fields: Any,
) -> PortfolioPosition | None:
    pos = await session.get(PortfolioPosition, position_id)
    if pos is None or pos.user_id != user_id:
        return None
    for key, value in fields.items():
        if value is not None and hasattr(pos, key):
            setattr(pos, key, value)
    pos.updated_at = utcnow()
    session.add(pos)
    await session.commit()
    await session.refresh(pos)
    return pos


async def delete_position(session: AsyncSession, user_id: int, position_id: int) -> bool:
    pos = await session.get(PortfolioPosition, position_id)
    if pos is None or pos.user_id != user_id:
        return False
    await session.delete(pos)
    await session.commit()
    return True


async def portfolio_summary(session: AsyncSession, user_id: int, portfolio_id: int | None = None) -> dict:
    """Compute portfolio-level summary: total MV, cost, P&L, beta, 1-day VaR, top gainer/loser."""
    positions = await list_positions(session, user_id, portfolio_id)
    if not positions:
        return {
            "total_market_value": 0.0,
            "total_cost": 0.0,
            "total_pnl_dollar": 0.0,
            "total_pnl_pct": None,
            "portfolio_beta": None,
            "var_1d_95": None,
            "top_gainer": None,
            "top_loser": None,
            "positions": 0,
        }

    total_mv = sum(p.get("market_value") or 0 for p in positions)
    total_cost = sum(p.get("cost_total") or 0 for p in positions)
    total_pnl = sum(p.get("pnl_dollar") or 0 for p in positions)
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost else None

    # Portfolio beta (weighted avg)
    beta_weighted = 0.0
    beta_denom = 0.0
    for p in positions:
        b = p.get("beta")
        mv = p.get("market_value") or 0
        if b is not None and mv:
            beta_weighted += b * mv
            beta_denom += mv
    portfolio_beta = (beta_weighted / beta_denom) if beta_denom > 0 else None

    # 1-day 95% VaR (parametric, log-normal): 1.65 x daily_vol x market_value (portfolio level)
    # Use weighted portfolio vol (simplified: assume zero correlation)
    var_1d_95: float | None = None
    try:
        weights = {p["symbol"]: p["market_value"] for p in positions if p.get("market_value")}
        if weights:
            rets = pd.concat({sym: await _daily_returns(session, sym) for sym in weights}, axis=1)
            rep = risk.parametric_var_es(weights, risk.shrunk_cov(rets.tail(252)), 0.95, 1)
            var_1d_95 = round(rep["var"], 2) if rep.get("var") is not None else None
    except Exception as exc:
        log.debug("covariance VaR failed, using independent-vol fallback: %s", exc)
    if var_1d_95 is None and total_mv > 0:
        var_sum_sq = 0.0
        has_vol = False
        for p in positions:
            dv = p.get("daily_vol")
            mv = p.get("market_value") or 0
            if dv is not None and mv:
                var_sum_sq += (dv * mv) ** 2
                has_vol = True
        if has_vol:
            port_dollar_vol = math.sqrt(var_sum_sq)
            var_1d_95 = round(1.65 * port_dollar_vol, 2)

    # Top gainer / loser by pnl_pct
    ranked = [p for p in positions if p.get("pnl_pct") is not None]
    ranked.sort(key=lambda x: x.get("pnl_pct") or 0, reverse=True)
    top_gainer = ranked[0]["symbol"] if ranked else None
    top_loser = ranked[-1]["symbol"] if ranked else None

    return {
        "total_market_value": round(total_mv, 2),
        "total_cost": round(total_cost, 2),
        "total_pnl_dollar": round(total_pnl, 2),
        "total_pnl_pct": round(total_pnl_pct, 4) if total_pnl_pct is not None else None,
        "portfolio_beta": round(portfolio_beta, 4) if portfolio_beta is not None else None,
        "var_1d_95": var_1d_95,
        "top_gainer": top_gainer,
        "top_loser": top_loser,
        "positions": len(positions),
    }


# -- risk ---------------------------------------------------------------------

async def _history_closes(session: AsyncSession, symbols: list[str], since: str = "2019-12-01") -> pd.DataFrame:
    rows = (
        await session.execute(
            select(Bar.symbol, Bar.ts, Bar.close).where(
                Bar.symbol.in_(symbols), Bar.timeframe == "1d", Bar.ts >= pd.Timestamp(since).to_pydatetime()
            )
        )
    ).all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["symbol", "ts", "close"])
    df["ts"] = pd.to_datetime(df["ts"]).dt.normalize()
    return df.pivot_table(index="ts", columns="symbol", values="close", aggfunc="last").sort_index()


async def _rate_betas(session: AsyncSession, returns: pd.DataFrame) -> dict[str, float | None] | None:
    """OLS sensitivity of each symbol's daily return to the daily change in the 10y yield (pp)."""
    rows = (
        await session.execute(
            select(MacroObservation.date, MacroObservation.value).where(
                MacroObservation.series_id == "DGS10", MacroObservation.value.is_not(None)
            )
        )
    ).all()
    if len(rows) < 60 or returns.empty:
        return None
    y10 = pd.Series({pd.Timestamp(d): float(v) for d, v in rows}).sort_index().diff().dropna()
    out: dict[str, float | None] = {}
    idx = pd.to_datetime(returns.index).normalize()
    r = returns.copy()
    r.index = idx
    for sym in r.columns:
        joined = pd.concat([r[sym], y10], axis=1, join="inner").dropna()
        if len(joined) < 60 or joined.iloc[:, 1].var() == 0:
            out[sym] = None
            continue
        out[sym] = float(joined.iloc[:, 0].cov(joined.iloc[:, 1]) / joined.iloc[:, 1].var())
    return out


async def portfolio_risk(session: AsyncSession, user_id: int, portfolio_id: int | None = None,
                         conf: float = 0.95, horizon_days: int = 1) -> dict:
    pf = await resolve_portfolio(session, user_id, portfolio_id)
    key = f"portfolio:risk:{pf.id}:{conf}:{horizon_days}"
    positions = await list_positions(session, user_id, pf.id)
    weights: dict[str, float] = {}
    for p in positions:
        if p.get("market_value"):
            weights[p["symbol"]] = weights.get(p["symbol"], 0.0) + float(p["market_value"])
    sig = (tuple(sorted((k, round(v, 0)) for k, v in weights.items())),)
    hit = cache.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]

    base = {"portfolio_id": pf.id, "name": pf.name, "as_of": iso(utcnow())}
    if not weights:
        report = risk.portfolio_risk_report({}, pd.DataFrame())
        return {**base, **report}

    rets = {sym: await _daily_returns(session, sym, days=504) for sym in weights}
    spy = await _daily_returns(session, "SPY", days=504)
    returns = pd.concat(rets, axis=1).sort_index()
    mkt = await _market_data(session, list(weights))
    betas = {s: (mkt.get(s) or {}).get("beta") for s in weights}
    sectors = {
        t.symbol: (t.sector or "Unknown")
        for t in (await session.execute(select(Ticker).where(Ticker.symbol.in_(list(weights))))).scalars()
    }
    history = await _history_closes(session, list(weights) + ["SPY"])
    rate_betas = await _rate_betas(session, returns)
    report = risk.portfolio_risk_report(
        weights, returns.tail(252), betas=betas, sectors=sectors, rate_betas=rate_betas,
        history=history if not history.empty else None, conf=conf, horizon_days=horizon_days,
    )
    if len(spy) > 30:
        port = (returns.tail(252).fillna(0) * pd.Series(weights) / sum(weights.values())).sum(axis=1)
        joined = pd.concat([port, spy], axis=1, join="inner").dropna()
        if len(joined) > 30 and joined.iloc[:, 1].var() > 0:
            report["realized_beta"] = round(float(joined.iloc[:, 0].cov(joined.iloc[:, 1]) / joined.iloc[:, 1].var()), 4)
    out = {**base, **report}
    cache.set(key, (sig, out), ttl=300)
    return out


# -- imports ------------------------------------------------------------------

_CSV_ALIASES = {
    "symbol": {"symbol", "ticker", "sym", "instrument", "security"},
    "shares": {"shares", "quantity", "qty", "units", "position"},
    "cost_basis": {"cost_basis", "cost", "avg_cost", "average_cost", "price", "avg_price", "cost_per_share", "basis"},
    "notes": {"notes", "note", "comment", "description"},
}


def _num(raw: str) -> float | None:
    raw = (raw or "").strip().replace(",", "").replace("$", "")
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    try:
        v = float(raw)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_positions_csv(text: str) -> dict:
    """Parse a broker-style CSV -> {rows: [{line, symbol, shares, cost_basis, notes}], errors: [{line, error}]}.

    Header names are matched case-insensitively against common aliases; symbol and shares are
    required, cost basis defaults to 0 when the column is absent.
    """
    import csv
    import io

    from app.services.symbols import canonical, is_valid_symbol

    text = text.lstrip("")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header:
        return {"rows": [], "errors": [{"line": 1, "error": "Empty file"}]}
    norm = [h.strip().lower().replace(" ", "_").replace("/", "_") for h in header]
    cols: dict[str, int] = {}
    for field, aliases in _CSV_ALIASES.items():
        for i, h in enumerate(norm):
            if h in aliases:
                cols[field] = i
                break
    missing = [f for f in ("symbol", "shares") if f not in cols]
    if missing:
        return {"rows": [], "errors": [{"line": 1, "error": f"Missing column(s): {', '.join(missing)}"}]}
    rows: list[dict] = []
    errors: list[dict] = []
    for lineno, rec in enumerate(reader, start=2):
        if not any(c.strip() for c in rec):
            continue
        get = lambda f: rec[cols[f]] if f in cols and cols[f] < len(rec) else ""  # noqa: E731
        symbol = canonical(get("symbol").strip())
        if not symbol or not is_valid_symbol(symbol):
            errors.append({"line": lineno, "error": f"Invalid symbol {get('symbol')!r}"})
            continue
        shares = _num(get("shares"))
        if shares is None or shares <= 0:
            errors.append({"line": lineno, "error": f"Invalid shares {get('shares')!r}"})
            continue
        cost = _num(get("cost_basis")) if "cost_basis" in cols else 0.0
        if cost is None or cost < 0:
            errors.append({"line": lineno, "error": f"Invalid cost basis {get('cost_basis')!r}"})
            continue
        rows.append({"line": lineno, "symbol": symbol, "shares": shares, "cost_basis": cost,
                     "notes": get("notes").strip()[:500]})
        if len(rows) > 2000:
            errors.append({"line": lineno, "error": "Too many rows (max 2000)"})
            break
    return {"rows": rows, "errors": errors}


async def import_positions(session: AsyncSession, user_id: int, rows: list[dict], portfolio_id: int | None,
                           replace: bool = False, dry_run: bool = True) -> dict:
    pf = await resolve_portfolio(session, user_id, portfolio_id)
    result = {"portfolio_id": pf.id, "dry_run": dry_run, "replace": replace, "count": len(rows), "rows": rows}
    if dry_run or not rows:
        return result
    if replace:
        await session.execute(
            delete(PortfolioPosition).where(PortfolioPosition.user_id == user_id, PortfolioPosition.portfolio_id == pf.id)
        )
    for r in rows:
        await add_position(session, user_id, r["symbol"], r["shares"], r["cost_basis"], r.get("notes", ""),
                           portfolio_id=pf.id, commit=False)
    await session.commit()
    return result


def alpaca_rows(positions: list[dict]) -> list[dict]:
    from app.services.symbols import canonical

    out = []
    for i, p in enumerate(positions, start=1):
        qty = safe_float(p.get("qty"))
        if not qty or qty <= 0 or p.get("asset_class", "us_equity") != "us_equity":
            continue  # shorts/options/crypto are out of scope for the long-only tracker
        out.append({"line": i, "symbol": canonical(str(p.get("symbol") or "")), "shares": qty,
                    "cost_basis": safe_float(p.get("avg_entry_price")) or 0.0, "notes": "Imported from Alpaca paper"})
    return out
