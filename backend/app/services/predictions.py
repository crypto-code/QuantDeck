from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.ml.features import compute_features
from app.ml.predictor import _baseline
from app.models import PredictionCache
from app.services import bars, signals
from app.services.symbols import canonical
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

_worker_down_until = 0.0
_worker_client_instance: httpx.AsyncClient | None = None
_worker_client_loop: asyncio.AbstractEventLoop | None = None
_locks: dict[tuple[str, int], asyncio.Lock] = {}


def _get_pred_lock(symbol: str, horizon: int) -> asyncio.Lock:
    key = (symbol, horizon)
    if key not in _locks:
        _locks[key] = asyncio.Lock()
    return _locks[key]


async def _worker_client() -> httpx.AsyncClient:
    global _worker_client_instance, _worker_client_loop
    loop = asyncio.get_running_loop()
    client = _worker_client_instance
    if client is not None and not client.is_closed and _worker_client_loop is loop:
        return client
    if client is not None and not client.is_closed:
        await client.aclose()
    client = httpx.AsyncClient(timeout=75.0)
    _worker_client_instance = client
    _worker_client_loop = loop
    return client


async def close() -> None:
    global _worker_client_instance, _worker_client_loop
    client = _worker_client_instance
    _worker_client_instance = None
    _worker_client_loop = None
    if client is not None and not client.is_closed:
        await client.aclose()


async def _remote_prediction(symbol: str, horizon: int, force: bool) -> dict[str, Any] | None:
    global _worker_down_until
    if time.time() < _worker_down_until:
        return None
    try:
        client = await _worker_client()
        resp = await client.post(
            f"{settings.ml_worker_url}/predict",
            json={"symbol": symbol, "horizon": horizon, "force": force, "allow_chronos": True},
        )
        if resp.status_code >= 400:
            raise RuntimeError(resp.text[:200])
        return resp.json()
    except Exception as exc:
        log.debug("Worker prediction unavailable for %s: %s", symbol, exc)
        _worker_down_until = time.time() + 30
        return None


async def _local_baseline(
    session: AsyncSession,
    symbol: str,
    horizon: int,
    featured=None,
) -> dict[str, Any]:
    if featured is not None:
        return _baseline(featured, horizon)
    frame = await bars.load_daily_frame(session, symbol, years=4)
    if frame.empty:
        return _baseline(frame, horizon)
    spy = await bars.load_daily_frame(session, "SPY", years=4)
    sig = await signals.load_signal_frame(session, symbol)
    featured = compute_features(frame, spy_df=spy, signal_df=sig)
    return _baseline(featured, horizon)


async def _cache_payload(session: AsyncSession, payload: dict[str, Any], hours: float) -> None:
    symbol = payload["symbol"]
    horizon = payload["horizon"]
    expires = utcnow() + timedelta(hours=hours)
    stmt = sqlite_insert(PredictionCache).values(
        symbol=symbol,
        horizon=horizon,
        model_version=payload.get("model_version", ""),
        fingerprint=payload.get("model_version", ""),
        payload_json=payload,
        created_at=utcnow(),
        expires_at=expires,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["symbol", "horizon"],
        set_={
            "model_version": payload.get("model_version", ""),
            "fingerprint": payload.get("model_version", ""),
            "payload_json": payload,
            "created_at": utcnow(),
            "expires_at": expires,
        },
    )
    await session.execute(stmt)
    await session.commit()


async def get_prediction(
    session: AsyncSession,
    symbol: str,
    horizon: int = 5,
    force: bool = False,
    allow_remote: bool = True,
    featured=None,
) -> dict[str, Any]:
    symbol = canonical(symbol)
    horizon = int(horizon)

    # Fast path: check cache before acquiring the lock
    if not force:
        cached = (
            await session.execute(
                select(PredictionCache).where(
                    PredictionCache.symbol == symbol, PredictionCache.horizon == horizon
                )
            )
        ).scalar_one_or_none()
        if cached and cached.expires_at > utcnow():
            payload = dict(cached.payload_json)
            payload["cached"] = True
            return payload

    # Single-flight: serialize concurrent requests for the same (symbol, horizon)
    async with _get_pred_lock(symbol, horizon):
        # Re-check under lock - another coroutine may have populated the cache
        if not force:
            cached = (
                await session.execute(
                    select(PredictionCache).where(
                        PredictionCache.symbol == symbol, PredictionCache.horizon == horizon
                    )
                )
            ).scalar_one_or_none()
            if cached and cached.expires_at > utcnow():
                payload = dict(cached.payload_json)
                payload["cached"] = True
                return payload

        payload = None
        if allow_remote and settings.predict_on_demand:
            payload = await _remote_prediction(symbol, horizon, force)
        if payload is None:
            payload = await _local_baseline(session, symbol, horizon, featured=featured)
            payload["fallback"] = True
        payload.update({"symbol": symbol, "horizon": horizon, "as_of": iso(utcnow()), "cached": False})
        await _cache_payload(
            session,
            payload,
            hours=settings.prediction_ttl_hours if not payload.get("fallback") else 0.25,
        )
        return payload


async def get_predictions(
    session: AsyncSession, symbol: str, horizons: list[int], force: bool = False
) -> dict[int, dict]:
    out = {}
    for horizon in horizons:
        out[int(horizon)] = await get_prediction(session, symbol, int(horizon), force=force)
    return out
