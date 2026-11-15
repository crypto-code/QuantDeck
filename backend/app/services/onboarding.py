from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import settings
from app.db import SessionLocal
from app.models import TickerSyncStatus
from app.services import bars, news as news_service, signals, yfinance_client
from app.services.assets import update_ticker_profile
from app.services.symbols import canonical
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

_locks: dict[str, asyncio.Lock] = {}
_tasks: dict[str, asyncio.Task] = {}

STAGES = [
    ("profile", 6, "Loading company profile"),
    ("daily_bars", 22, "Syncing price history"),
    ("intraday", 30, "Syncing last 30 days of intraday bars"),
    ("news", 52, "Pulling the last 30 days of news"),
    ("sentiment", 70, "Scoring news sentiment and signals"),
    ("insights", 84, "Computing technicals and insights"),
    ("prediction", 96, "Running the forecasting models"),
]


async def _set_status(
    symbol: str,
    status: str,
    stage: str,
    progress: float,
    message: str = "",
    started: bool = False,
    finished: bool = False,
) -> None:
    try:
        async with SessionLocal() as session:
            row = await session.get(TickerSyncStatus, symbol)
            if row is None:
                row = TickerSyncStatus(symbol=symbol)
            row.status = status
            row.stage = stage
            row.progress = max(0.0, min(100.0, progress))
            row.message = message
            row.updated_at = utcnow()
            if started:
                row.started_at = utcnow()
            if finished:
                row.finished_at = utcnow()
            session.add(row)
            await session.commit()
    except Exception as exc:  # pragma: no cover
        log.debug("Sync status update failed for %s: %s", symbol, exc)


async def get_status(session, symbol: str) -> dict[str, Any]:
    row = await session.get(TickerSyncStatus, canonical(symbol))
    if row is None:
        return {
            "symbol": canonical(symbol),
            "status": "pending",
            "stage": "queued",
            "progress": 0,
            "message": "Not synced yet",
            "started_at": None,
            "finished_at": None,
            "updated_at": None,
        }
    return {
        "symbol": row.symbol,
        "status": row.status,
        "stage": row.stage,
        "progress": row.progress,
        "message": row.message,
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
        "updated_at": iso(row.updated_at),
    }


async def _call_prediction(symbol: str, horizon: int = 5) -> bool:
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{settings.ml_worker_url}/predict",
                json={"symbol": symbol, "horizon": horizon, "force": True},
            )
            return resp.status_code < 400
    except Exception as exc:  # pragma: no cover
        log.info("Prediction worker unavailable for %s: %s", symbol, exc)
        return False


async def onboard_ticker(symbol: str, include_prediction: bool = True) -> dict[str, Any]:
    symbol = canonical(symbol)
    lock = _locks.setdefault(symbol, asyncio.Lock())
    if lock.locked():
        return {"symbol": symbol, "status": "running", "message": "Sync already in progress"}

    async with lock:
        await _set_status(symbol, "running", "profile", 2, "Starting sync", started=True)
        warnings: list[str] = []
        try:
            info = await yfinance_client.fetch_info(symbol)
            async with SessionLocal() as session:
                if info.get("name"):
                    await update_ticker_profile(session, symbol, info)
            await _set_status(symbol, "running", "daily_bars", 10, "Syncing 20 years of daily bars")

            async with SessionLocal() as session:
                written = await bars.ensure_daily_bars(session, symbol, years=20, force=False)

            await _set_status(
                symbol, "running", "intraday", 28, "Syncing last 30 days of intraday bars"
            )
            try:
                async with SessionLocal() as session:
                    await bars.ensure_intraday_bars(session, symbol, "5m", days=30, force=True)
            except Exception as exc:  # pragma: no cover
                warnings.append(f"intraday: {exc}")

            await _set_status(symbol, "running", "news", 42, "Pulling the last 30 days of news")
            try:
                async with SessionLocal() as session:
                    inserted = await news_service.ingest_for_symbols(session, [symbol], days=30)
            except Exception as exc:  # pragma: no cover
                inserted = {}
                warnings.append(f"news: {exc}")

            await _set_status(symbol, "running", "sentiment", 66, "Scoring sentiment and signals")
            try:
                async with SessionLocal() as session:
                    await signals.score_pending(session, limit=120)
                    await signals.update_ticker_signals(session, symbol)
            except Exception as exc:  # pragma: no cover
                warnings.append(f"signals: {exc}")

            await _set_status(symbol, "running", "insights", 82, "Computing technicals and insights")
            try:
                from app.services.insights import build_insights

                async with SessionLocal() as session:
                    await build_insights(session, symbol, allow_prediction=False)
            except Exception as exc:  # pragma: no cover
                warnings.append(f"insights: {exc}")

            prediction_ok = False
            if include_prediction:
                await _set_status(
                    symbol, "running", "prediction", 92, "Running forecasting models"
                )
                prediction_ok = await _call_prediction(symbol)

            message = "Ready"
            if warnings:
                message = "Ready with warnings: " + "; ".join(warnings)[:300]
            if include_prediction and not prediction_ok:
                message = (message + " · predictions queued").strip(" ·")
            await _set_status(symbol, "ready", "done", 100, message, finished=True)
            return {
                "symbol": symbol,
                "status": "ready",
                "daily_bars": written,
                "news": sum(inserted.values()) if inserted else 0,
                "prediction": prediction_ok,
                "warnings": warnings,
            }
        except Exception as exc:  # pragma: no cover
            log.warning("Onboarding failed for %s: %s", symbol, exc)
            await _set_status(symbol, "failed", "error", 100, str(exc)[:300], finished=True)
            return {"symbol": symbol, "status": "failed", "error": str(exc)[:300]}


def start_onboarding(symbol: str, include_prediction: bool = True) -> None:
    symbol = canonical(symbol)
    existing = _tasks.get(symbol)
    if existing is not None and not existing.done():
        return
    task = asyncio.create_task(onboard_ticker(symbol, include_prediction=include_prediction))
    _tasks[symbol] = task

    def _cleanup(_t: asyncio.Task) -> None:
        _tasks.pop(symbol, None)

    task.add_done_callback(_cleanup)
