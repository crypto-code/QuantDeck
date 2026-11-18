from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import SessionLocal, init_db
from app.routers import market, stream, system, users, watchlist
from app.routers import alerts, ml, news, tickers
from app.routers import auth as auth_router
from app.routers import portfolio, research, screener, workspaces
from app.routers import simulator
from app.services import alpaca, finnhub, yfinance_client
from app.services.assets import backfill_ticker_profiles, seed_assets
from app.services.quote_hub import hub

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
)
log = logging.getLogger("alphascope")


async def _bootstrap() -> None:
    try:
        async with SessionLocal() as session:
            count = await seed_assets(session)
            log.info("Asset directory ready (%s new rows)", count)
            fixed = await backfill_ticker_profiles(session)
            if fixed:
                log.info("Backfilled %s ticker profiles from fundamentals", fixed)
    except Exception as exc:  # pragma: no cover
        log.warning("Asset bootstrap failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await hub.start()
    bootstrap_task = asyncio.create_task(_bootstrap())
    scheduler = None
    if settings.enable_scheduler:
        try:
            from app.jobs.scheduler import start_scheduler

            scheduler = start_scheduler()
        except Exception as exc:  # pragma: no cover
            log.warning("Scheduler failed to start: %s", exc)
    log.info("AlphaScope API ready on %s", settings.environment)
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    bootstrap_task.cancel()
    await hub.stop()
    await alpaca.close()
    await finnhub.close()


app = FastAPI(
    title="AlphaScope API",
    version="0.1.0",
    description="Local-first US equity research dashboard with predictive modeling.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if os.environ.get("ALPHASCOPE_DESKTOP") == "1":
    # Desktop shell loads the SPA from this origin; lock down what the page may load/connect to.
    _CSP = (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob: https:; "
        "connect-src 'self' ws://127.0.0.1:* http://127.0.0.1:*; "
        "frame-src 'none'; object-src 'none'; base-uri 'self'; form-action 'self'"
    )

    @app.middleware("http")
    async def _desktop_security_headers(request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Content-Security-Policy", _CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response


app.include_router(auth_router.router)
app.include_router(users.router)
app.include_router(watchlist.router)
app.include_router(screener.router)
app.include_router(market.router)
app.include_router(system.router)
app.include_router(stream.router)
app.include_router(news.router)
app.include_router(alerts.router)
app.include_router(tickers.router)
app.include_router(ml.router)
app.include_router(portfolio.router)
app.include_router(workspaces.router)
app.include_router(research.router)
app.include_router(simulator.router)


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
        "market_keys": settings.has_market_keys,
    }

_DIST = Path(settings.static_dir)
if not (_DIST / "index.html").exists():
    _DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

if (_DIST / "index.html").exists():
    _assets = _DIST / "assets"
    if _assets.exists():
        app.mount("/assets", StaticFiles(directory=_assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith(("api/", "ws/")):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (_DIST / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(_DIST.resolve()):
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html", headers={"Cache-Control": "no-cache"})
