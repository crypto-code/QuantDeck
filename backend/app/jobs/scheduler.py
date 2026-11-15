from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import delete, select

from app.config import settings
from app.db import SessionLocal
from app.models import Alert, JobRun, TickerSyncStatus, WatchlistItem
from app.services import alerts_service, bars, insights, news as news_service, signals
from app.services.market_clock import is_extended_session, is_market_open
from app.services.onboarding import start_onboarding
from app.services.predictions import get_prediction
from app.services.symbols import canonical
from app.utils import utcnow

log = logging.getLogger(__name__)


async def _watch_symbols(limit: int = 40) -> list[str]:
    async with SessionLocal() as session:
        rows = await session.execute(
            select(WatchlistItem.symbol).distinct().limit(limit)
        )
        return [canonical(symbol) for symbol in rows.scalars()]


async def _record(job: str, status: str, detail: str = "") -> None:
    try:
        async with SessionLocal() as session:
            session.add(JobRun(job=job, status=status, detail=detail[:2000], started_at=utcnow(), finished_at=utcnow()))
            await session.commit()
    except Exception as exc:  # pragma: no cover
        log.debug("JobRun write failed: %s", exc)


def _guard(name):
    def decorator(func):
        async def wrapper(*args, **kwargs):
            started = time.time()
            try:
                detail = await func(*args, **kwargs)
                await _record(name, "ok", f"{detail or ''} in {time.time() - started:.1f}s")
            except Exception as exc:  # pragma: no cover
                log.warning("Scheduler job %s failed: %s", name, exc)
                await _record(name, "error", str(exc))
        wrapper.__name__ = f"job_{name}"
        return wrapper

    return decorator


@_guard("news")
async def news_cycle() -> str:
    symbols = await _watch_symbols(30)
    if not symbols:
        return "no symbols"
    async with SessionLocal() as session:
        inserted = await news_service.ingest_for_symbols(session, symbols, days=3)
        await signals.score_pending(session, limit=120)
        await alerts_service.generate_alerts(session, hours=24)
        for symbol in symbols[:25]:
            try:
                await signals.update_ticker_signals(session, symbol)
            except Exception:
                pass
    return f"{sum(inserted.values())} news"


@_guard("bars")
async def bars_cycle() -> str:
    if not (await is_market_open() or await is_extended_session()):
        return "market closed"
    symbols = await _watch_symbols(25)
    async with SessionLocal() as session:
        for symbol in symbols:
            try:
                await bars.ensure_daily_bars(session, symbol, years=20, force=False)
            except Exception:
                pass
        for symbol in symbols[:12]:
            try:
                await bars.ensure_intraday_bars(session, symbol, "5m", days=5, force=True)
            except Exception:
                pass
    return f"{len(symbols)} symbols"


@_guard("signals")
async def signals_cycle() -> str:
    symbols = await _watch_symbols(40)
    async with SessionLocal() as session:
        for symbol in symbols:
            try:
                await signals.update_ticker_signals(session, symbol)
            except Exception:
                pass
    return f"{len(symbols)} symbols"


@_guard("insights")
async def insights_cycle() -> str:
    symbols = await _watch_symbols(8)
    async with SessionLocal() as session:
        for symbol in symbols:
            try:
                await insights.build_insights(session, symbol, allow_prediction=False)
            except Exception:
                pass
    return f"{len(symbols)} refreshed"


@_guard("predictions")
async def predictions_cycle() -> str:
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{settings.ml_worker_url}/health")
            if resp.status_code != 200:
                return "worker offline"
    except Exception:
        return "worker offline"
    symbols = await _watch_symbols(15)
    ok = 0
    async with SessionLocal() as session:
        for symbol in symbols:
            try:
                payload = await get_prediction(session, symbol, 5, force=False, allow_remote=True)
                if payload and not payload.get("fallback"):
                    ok += 1
            except Exception:
                pass
    return f"{ok}/{len(symbols)} predicted"


@_guard("onboarding_retry")
async def onboarding_retry() -> str:
    async with SessionLocal() as session:
        rows = list(
            (
                await session.execute(
                    select(TickerSyncStatus)
                    .where(TickerSyncStatus.status.in_(["failed", "pending"]))
                    .where(TickerSyncStatus.updated_at < utcnow() - timedelta(minutes=20))
                    .limit(3)
                )
            ).scalars()
        )
        watch = set(
            (await session.execute(select(WatchlistItem.symbol).distinct())).scalars()
        )
    started = 0
    for row in rows:
        if row.symbol in watch:
            start_onboarding(row.symbol)
            started += 1
    return f"{started} retried"


@_guard("weekly_train")
async def weekly_train() -> str:
    if not settings.enable_scheduler:
        return "disabled"
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{settings.ml_worker_url}/train",
                json={"preset": "standard", "horizons": [1, 5, 10]},
            )
            if resp.status_code == 202:
                return "queued"
            return f"status {resp.status_code}"
    except Exception:
        return "worker offline"


@_guard("purge")
async def purge_cycle() -> str:
    async with SessionLocal() as session:
        removed = await signals.purge_old(session, days=400)
        old_alerts = await session.execute(
            delete(Alert).where(Alert.created_at < utcnow() - timedelta(days=120))
        )
        old_runs = await session.execute(
            delete(JobRun).where(JobRun.started_at < utcnow() - timedelta(days=30))
        )
        await session.commit()
    return f"news={removed} alerts={old_alerts.rowcount} runs={old_runs.rowcount}"


def start_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="America/New_York")
    scheduler.add_job(news_cycle, "interval", minutes=settings.news_poll_minutes_open, id="news", max_instances=1, coalesce=True)
    scheduler.add_job(bars_cycle, "interval", minutes=30, id="bars", max_instances=1, coalesce=True)
    scheduler.add_job(signals_cycle, "interval", minutes=30, id="signals", max_instances=1, coalesce=True)
    scheduler.add_job(insights_cycle, "interval", minutes=20, id="insights", max_instances=1, coalesce=True)
    scheduler.add_job(predictions_cycle, "interval", hours=4, id="predictions", max_instances=1, coalesce=True)
    scheduler.add_job(onboarding_retry, "interval", minutes=5, id="onboarding_retry", max_instances=1, coalesce=True)
    scheduler.add_job(weekly_train, CronTrigger(day_of_week="sun", hour=18, minute=0), id="weekly_train")
    scheduler.add_job(purge_cycle, CronTrigger(hour=3, minute=30), id="purge")
    scheduler.start()
    log.info("Scheduler started with %s jobs", len(scheduler.get_jobs()))
    return scheduler
