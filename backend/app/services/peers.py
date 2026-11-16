from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FundamentalSnapshot, Ticker
from app.services.fundamental_schema import derive_metrics
from app.utils import safe_float

log = logging.getLogger(__name__)

_METRICS = ["pe_ttm", "pb", "ps", "ev_to_ebitda", "revenue_growth", "profit_margin", "roe", "beta", "market_cap"]


def _percentile_rank(value: float | None, peers_values: list[float]) -> int | None:
    """Return 0-100 percentile rank of value vs peer distribution (higher = better rank)."""
    if value is None or not peers_values:
        return None
    all_values = sorted(peers_values)
    n = len(all_values)
    below = sum(1 for v in all_values if v < value)
    return int(round(below / n * 100))


def _extract_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    derived = derive_metrics(payload)
    mc = safe_float(derived.get("market_cap"))
    pe = safe_float(derived.get("pe_ttm"))
    pb = safe_float(derived.get("pb"))
    ps = safe_float(derived.get("ps"))
    rev_growth = safe_float(derived.get("revenue_growth"))
    profit_margin = safe_float(derived.get("profit_margin"))
    roe = safe_float(derived.get("roe"))
    beta = safe_float(derived.get("beta"))

    # ev_to_ebitda: EV / EBITDA
    ev = safe_float(derived.get("enterprise_value"))
    ebitda: float | None = None
    op_inc = safe_float(derived.get("operating_income"))
    dep = safe_float(derived.get("depreciation"))
    if op_inc is not None and dep is not None:
        ebitda = op_inc + dep
    ev_to_ebitda: float | None = None
    if ev is not None and ebitda and ebitda > 0:
        ev_to_ebitda = ev / ebitda

    return {
        "market_cap": mc,
        "pe_ttm": pe,
        "pb": pb,
        "ps": ps,
        "ev_to_ebitda": ev_to_ebitda,
        "revenue_growth": rev_growth,
        "profit_margin": profit_margin,
        "roe": roe,
        "beta": beta,
    }


def _display_name(snap: FundamentalSnapshot | None, ticker: Ticker | None) -> str:
    """Prefer the provider's company name; Ticker.name can be a symbol placeholder."""
    name = str((snap.payload_json or {}).get("name") or "") if snap is not None else ""
    if not name and ticker is not None and ticker.name and ticker.name != ticker.symbol:
        name = ticker.name
    return name or (snap.symbol if snap is not None else (ticker.symbol if ticker else ""))


async def get_peers(session: AsyncSession, symbol: str) -> dict:
    symbol = symbol.upper()

    # Determine sector for this symbol
    ticker_row = await session.get(Ticker, symbol)
    snapshot_row = await session.get(FundamentalSnapshot, symbol)

    sector = ""
    if ticker_row:
        sector = ticker_row.sector or ""
    if not sector and snapshot_row:
        payload = derive_metrics(dict(snapshot_row.payload_json or {}))
        sector = payload.get("sector") or ""

    subject_metrics: dict[str, Any] = {}
    if snapshot_row:
        subject_metrics = _extract_metrics(dict(snapshot_row.payload_json or {}))

    if not sector:
        return {
            "symbol": symbol,
            "sector": sector,
            "peers": [],
            "ranks": {},
        }

    # Find tickers in same sector (up to 50 candidates)
    sector_tickers = list(
        (
            await session.execute(
                select(Ticker).where(Ticker.sector == sector, Ticker.symbol != symbol).limit(50)
            )
        ).scalars()
    )

    if not sector_tickers:
        return {"symbol": symbol, "sector": sector, "peers": [], "ranks": {}}

    peer_symbols = [t.symbol for t in sector_tickers]

    # Fetch fundamental snapshots for peers
    peer_snapshots = list(
        (
            await session.execute(
                select(FundamentalSnapshot).where(FundamentalSnapshot.symbol.in_(peer_symbols))
            )
        ).scalars()
    )

    peer_data = []
    for snap in peer_snapshots:
        metrics = _extract_metrics(dict(snap.payload_json or {}))
        if metrics.get("market_cap") is None and metrics.get("pe_ttm") is None:
            continue  # skip empty snapshots
        ticker_obj = next((t for t in sector_tickers if t.symbol == snap.symbol), None)
        peer_data.append({
            "symbol": snap.symbol,
            "name": _display_name(snap, ticker_obj),
            "is_subject": False,
            **metrics,
        })

    # Sort by market_cap desc, take top 8
    peer_data.sort(key=lambda x: x.get("market_cap") or 0, reverse=True)
    peer_data = peer_data[:8]

    # Compute percentile ranks for the subject symbol vs peers
    ranks: dict[str, int | None] = {}
    metric_keys = ["pe_ttm", "pb", "ps", "ev_to_ebitda", "revenue_growth", "profit_margin", "roe", "beta", "market_cap"]
    for metric in metric_keys:
        peer_values = [safe_float(p.get(metric)) for p in peer_data if safe_float(p.get(metric)) is not None]
        peer_values_clean = [v for v in peer_values if v is not None]
        subj_val = safe_float(subject_metrics.get(metric))
        ranks[metric] = _percentile_rank(subj_val, peer_values_clean)

    # Include the subject itself so the UI can highlight it alongside its peers.
    if subject_metrics:
        peer_data.append({
            "symbol": symbol,
            "name": _display_name(snapshot_row, ticker_row),
            "is_subject": True,
            **subject_metrics,
        })
        peer_data.sort(key=lambda x: x.get("market_cap") or 0, reverse=True)

    return {
        "symbol": symbol,
        "sector": sector,
        "peers": peer_data,
        "ranks": ranks,
    }
