from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)

BASE = "https://finnhub.io/api/v1"
_MAX_CONCURRENCY = 4
_client: httpx.AsyncClient | None = None
_rate_lock = asyncio.Lock()
_rate_semaphore = asyncio.Semaphore(_MAX_CONCURRENCY)
_last_call = 0.0


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def configured() -> bool:
    return bool(settings.finnhub_api_key)


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    global _last_call
    if not configured():
        return None
    params = dict(params or {})
    params["token"] = settings.finnhub_api_key

    # Reserve a rate-limit slot under the lock (don't hold lock during I/O)
    async with _rate_lock:
        now = time.monotonic()
        next_allowed = max(now, _last_call + 0.12)
        wait = next_allowed - now
        _last_call = next_allowed

    if wait > 0:
        await asyncio.sleep(wait)

    # Cap concurrency without holding the rate lock during the HTTP call
    async with _rate_semaphore:
        try:
            resp = await client().get(f"{BASE}{path}", params=params)
        except Exception as exc:
            log.debug("Finnhub request failed for %s: %s", path, exc)
            return None

    if resp.status_code == 429:
        log.warning("Finnhub rate limited for %s", path)
        return None
    if resp.status_code >= 400:
        log.debug("Finnhub %s -> %s %s", path, resp.status_code, resp.text[:200])
        return None
    try:
        return resp.json()
    except Exception:
        return None


async def quote(symbol: str) -> dict[str, Any] | None:
    data = await _get("/quote", {"symbol": symbol})
    if not data or not data.get("c"):
        return None
    return {
        "symbol": symbol.upper(),
        "price": float(data.get("c") or 0),
        "change": float(data.get("d") or 0),
        "change_pct": float(data.get("dp") or 0),
        "prev_close": float(data.get("pc") or 0),
        "open": float(data.get("o") or 0),
        "high": float(data.get("h") or 0),
        "low": float(data.get("l") or 0),
        "ts": int(data.get("t") or time.time()),
        "source": "finnhub",
    }


async def company_news(symbol: str, days: int = 7, from_date: str | None = None) -> list[dict[str, Any]]:
    to_d = date.today()
    from_d = datetime.strptime(from_date, "%Y-%m-%d").date() if from_date else to_d - timedelta(days=days)
    data = await _get(
        "/company-news",
        {"symbol": symbol, "from": from_d.isoformat(), "to": to_d.isoformat()},
    )
    return data or []


async def market_news(category: str = "general", limit: int = 30) -> list[dict[str, Any]]:
    data = await _get("/news", {"category": category})
    return (data or [])[:limit]


async def search_symbols(query: str) -> list[dict[str, Any]]:
    data = await _get("/search", {"q": query, "exchange": "US"})
    if not data:
        return []
    out = []
    for item in data.get("result", []):
        if item.get("type") in {"Common Stock", "ETP", "ADR", "REIT"}:
            out.append(
                {
                    "symbol": item.get("symbol", ""),
                    "name": item.get("description", ""),
                    "type": item.get("type", ""),
                }
            )
    return out[:20]


async def profile(symbol: str) -> dict[str, Any] | None:
    return await _get("/stock/profile2", {"symbol": symbol})


async def basic_financials(symbol: str) -> dict[str, Any] | None:
    return await _get("/stock/metric", {"symbol": symbol, "metric": "all"})


async def recommendation_trends(symbol: str) -> list[dict[str, Any]]:
    data = await _get("/stock/recommendation", {"symbol": symbol})
    return data or []


async def earnings_calendar(symbol: str) -> list[dict[str, Any]]:
    to_d = date.today() + timedelta(days=120)
    from_d = date.today() - timedelta(days=30)
    data = await _get(
        "/calendar/earnings",
        {"symbol": symbol, "from": from_d.isoformat(), "to": to_d.isoformat()},
    )
    if not data:
        return []
    return data.get("earningsCalendar", [])
