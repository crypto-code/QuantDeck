from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import (
    Bar,
    ModelRun,
    NewsItem,
    PredictionCache,
    Ticker,
    TrainingJob,
)
from app.services import alpaca, finnhub, yfinance_client

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/system", tags=["system"])


async def worker_health() -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{settings.ml_worker_url}/health")
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        return {"status": "offline", "error": str(exc)[:200]}


@router.get("/health")
async def health(session: AsyncSession = Depends(get_session)) -> dict:
    worker = await worker_health()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": "0.1.0",
        "data_sources": {
            "alpaca": alpaca.configured(),
            "finnhub": finnhub.configured(),
            "yfinance": True,
            "feed": settings.alpaca_feed,
        },
        "ml_worker": worker,
        "device": worker.get("device", "unknown"),
        "torch": worker.get("torch"),
        "chronos": worker.get("chronos", {"available": False}),
    }


@router.get("/cache-stats")
async def cache_stats(session: AsyncSession = Depends(get_session)) -> dict:
    async def count(model) -> int:
        return int(
            (await session.execute(select(func.count()).select_from(model))).scalar_one()
        )

    bars_count = await count(Bar)
    tickers = await count(Ticker)
    news = await count(NewsItem)
    predictions = await count(PredictionCache)
    models = await count(ModelRun)
    jobs = await count(TrainingJob)
    return {
        "bars": bars_count,
        "tickers": tickers,
        "news": news,
        "predictions": predictions,
        "models": models,
        "training_jobs": jobs,
    }


@router.get("/probe")
async def probe() -> dict:
    """Live connectivity check for the three data providers."""
    out: dict[str, Any] = {}
    quote = await finnhub.quote("AAPL")
    out["finnhub"] = {"ok": bool(quote), "sample": quote}
    clock = await alpaca.get_clock()
    out["alpaca"] = {"ok": bool(clock), "clock": clock}
    info = await yfinance_client.fetch_info("AAPL")
    out["yfinance"] = {"ok": bool(info.get("name")), "name": info.get("name")}
    return out
