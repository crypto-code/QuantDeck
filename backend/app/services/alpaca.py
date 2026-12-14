from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)

DATA_BASE = "https://data.alpaca.markets"
TRADING_BASE = "https://api.alpaca.markets"
PAPER_TRADING_BASE = "https://paper-api.alpaca.markets"


def trading_base() -> str:
    """Paper keys (PK...) are rejected by the live trading host with 401."""
    if settings.alpaca_trading_base:
        return settings.alpaca_trading_base.rstrip("/")
    return PAPER_TRADING_BASE if settings.alpaca_api_key_id.startswith("PK") else TRADING_BASE

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            headers={
                "APCA-API-KEY-ID": settings.alpaca_api_key_id,
                "APCA-API-SECRET-KEY": settings.alpaca_api_secret_key,
                "Accept": "application/json",
            },
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def configured() -> bool:
    return bool(settings.alpaca_api_key_id and settings.alpaca_api_secret_key)


TIMEFRAME_MAP = {
    "1m": "1Min",
    "5m": "5Min",
    "15m": "15Min",
    "30m": "30Min",
    "1h": "1Hour",
    "1d": "1Day",
}


async def get_bars(
    symbol: str,
    timeframe: str = "1Day",
    start: str | None = None,
    end: str | None = None,
    limit: int = 10000,
    feed: str | None = None,
    adjustment: str = "split",
) -> list[dict[str, Any]]:
    if not configured():
        return []
    tf = TIMEFRAME_MAP.get(timeframe, timeframe)
    params: dict[str, Any] = {
        "timeframe": tf,
        "limit": limit,
        "adjustment": adjustment,
        "feed": feed or settings.alpaca_feed,
    }
    if start:
        params["start"] = start
    if end:
        params["end"] = end
    bars: list[dict[str, Any]] = []
    page_token: str | None = None
    for _ in range(20):
        if page_token:
            params["page_token"] = page_token
        try:
            resp = await client().get(f"{DATA_BASE}/v2/stocks/{symbol}/bars", params=params)
            if resp.status_code == 429:
                log.warning("Alpaca rate limited on bars for %s", symbol)
                break
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:  # pragma: no cover - network dependent
            log.warning("Alpaca bars failed for %s: %s", symbol, exc)
            break
        chunk = payload.get("bars") or []
        bars.extend(chunk)
        page_token = payload.get("next_page_token")
        if not page_token or not chunk:
            break
    return bars


async def get_clock() -> dict[str, Any] | None:
    if not configured():
        return None
    try:
        resp = await client().get(f"{trading_base()}/v2/clock")
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # pragma: no cover
        log.warning("Alpaca clock failed: %s", exc)
        return None


async def get_assets(asset_class: str = "us_equity") -> list[dict[str, Any]]:
    if not configured():
        return []
    try:
        resp = await client().get(
            f"{trading_base()}/v2/assets",
            params={"status": "active", "asset_class": asset_class},
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # pragma: no cover
        log.warning("Alpaca assets failed: %s", exc)
        return []


async def get_snapshot(symbols: list[str]) -> dict[str, Any]:
    if not configured() or not symbols:
        return {}
    try:
        resp = await client().get(
            f"{DATA_BASE}/v2/stocks/snapshots",
            params={"symbols": ",".join(symbols), "feed": settings.alpaca_feed},
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:  # pragma: no cover
        log.debug("Alpaca snapshot failed: %s", exc)
        return {}


async def get_latest_trades(symbols: list[str]) -> dict[str, Any]:
    if not configured() or not symbols:
        return {}
    try:
        resp = await client().get(
            f"{DATA_BASE}/v2/stocks/trades/latest",
            params={"symbols": ",".join(symbols), "feed": settings.alpaca_feed},
        )
        resp.raise_for_status()
        return resp.json().get("trades", {})
    except Exception as exc:  # pragma: no cover
        log.debug("Alpaca latest trades failed: %s", exc)
        return {}


async def get_positions() -> list[dict[str, Any]]:
    """Open positions in the configured Alpaca (paper) account. Raises on HTTP/auth errors."""
    if not configured():
        raise RuntimeError("Alpaca keys are not configured")
    resp = await client().get(f"{trading_base()}/v2/positions")
    resp.raise_for_status()
    return resp.json()
