from __future__ import annotations

import asyncio
import logging
import multiprocessing as mp
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal, Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal, init_db
from app.ml import registry
from app.ml.device import configure_threads, device_report, warmup
from app.ml.predictor import predict_symbol
from app.ml.train import mark_job_failed_sync, train_process_entry
from app.models import ModelRun, TrainingJob
from app.utils import iso, utcnow

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("quantdeck.ml")

_train_lock = asyncio.Lock()
# Training runs in a child process: CPU-bound feature building and model fitting would
# otherwise hold the GIL and starve this server's event loop (health checks time out and the
# UI shows the worker as offline for the whole run).
_train_proc: mp.process.BaseProcess | None = None
_device_info: dict[str, Any] | None = None


def _training_active() -> bool:
    return bool(_train_proc is not None and _train_proc.is_alive())


class PredictRequest(BaseModel):
    symbol: str
    horizon: int = 5
    force: bool = False
    allow_chronos: bool = True


class TrainRequest(BaseModel):
    preset: str = "fast"
    symbols: list[str] | None = None
    horizons: list[int] = Field(default_factory=lambda: [5])
    epochs: int | None = None
    window: int | None = None
    batch_size: int | None = None
    include_chronos: bool | None = None
    target: Literal["absolute", "rank", "excess"] = "absolute"
    include_torch: bool | None = None
    device: str = "auto"
    universe: str = "custom"
    tune_hyperparams: bool = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup ---
    settings.ensure_dirs()
    await init_db()
    configure_threads(4)
    await _reconcile_stale_jobs()

    def _preload() -> None:
        for horizon in (1, 5, 10):
            try:
                artifacts = registry.load_artifacts(horizon)
                log.info("Preloaded h%s models: %s", horizon, sorted(artifacts.get("models", {})))
            except Exception as exc:  # pragma: no cover
                log.info("Preload h%s failed: %s", horizon, exc)
        try:
            warmup()
        except Exception as exc:  # pragma: no cover
            log.info("Device warmup failed: %s", exc)

    threading.Thread(target=_preload, daemon=True).start()
    log.info("ML worker ready on port %s", settings.ml_worker_port)

    yield

    # --- shutdown ---
    proc = _train_proc
    if proc is not None and proc.is_alive():
        log.warning("Stopping training process %s for worker shutdown", proc.pid)
        proc.terminate()
        await asyncio.to_thread(proc.join, 10)
        if proc.is_alive():
            proc.kill()


app = FastAPI(title="QuantDeck ML Worker", version="1.0", lifespan=lifespan)


@app.get("/")
async def root() -> dict:
    return {"service": "quantdeck-ml", "status": "ok"}


async def _reconcile_stale_jobs() -> None:
    """Jobs left queued/running by a previous worker process can never finish: mark them."""
    from sqlalchemy import update

    async with SessionLocal() as session:
        result = await session.execute(
            update(TrainingJob)
            .where(TrainingJob.status.in_(("queued", "running", "pending")))
            .values(status="failed", message="Interrupted: the ML worker restarted during training", finished_at=utcnow())
        )
        await session.commit()
        if result.rowcount:
            log.warning("Marked %s interrupted training job(s) as failed", result.rowcount)


def _device() -> dict[str, Any]:
    global _device_info
    if _device_info is None:
        _device_info = device_report()
    return _device_info


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "device": _device(),
        "training": _training_active(),
        "model_dir": str(settings.model_dir),
        "model_version": registry.active_version(),
        "time": iso(utcnow()),
    }


@app.post("/predict")
async def predict(payload: PredictRequest) -> dict:
    async with SessionLocal() as session:
        result = await predict_symbol(
            session,
            payload.symbol,
            horizon=payload.horizon,
            force=payload.force,
            allow_chronos=payload.allow_chronos,
        )
    return result


@app.post("/train", status_code=202)
async def train(payload: TrainRequest) -> dict:
    global _train_proc
    async with _train_lock:
        if _training_active():
            raise HTTPException(status_code=409, detail="A training job is already running")
        job = TrainingJob(
            kind="train",
            preset=payload.preset,
            params_json=payload.model_dump(),
            status="queued",
            message="Queued",
            created_at=utcnow(),
        )
        async with SessionLocal() as session:
            session.add(job)
            await session.commit()
            await session.refresh(job)
        job_id = job.id
        proc = mp.get_context("spawn").Process(
            target=train_process_entry,
            args=(job_id, payload.model_dump()),
            name=f"train-{job_id[:8]}",
            # Not daemonic: joblib/loky inside training may need to start worker processes.
            daemon=False,
        )
        proc.start()
        _train_proc = proc

    def _watch() -> None:
        proc.join()
        registry.clear_cache()
        if proc.exitcode != 0:
            log.error("Training process for job %s exited with code %s", job_id, proc.exitcode)
            mark_job_failed_sync(job_id, f"Training process exited unexpectedly (code {proc.exitcode})")

    threading.Thread(target=_watch, name=f"train-watch-{job_id[:8]}", daemon=True).start()
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs/{job_id}")
async def job_status(job_id: str) -> dict:
    async with SessionLocal() as session:
        job = await session.get(TrainingJob, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            "id": job.id,
            "kind": job.kind,
            "preset": job.preset,
            "status": job.status,
            "progress": job.progress,
            "message": job.message,
            "device": job.device,
            "created_at": iso(job.created_at),
            "started_at": iso(job.started_at),
            "finished_at": iso(job.finished_at),
        }


class RollbackRequest(BaseModel):
    version: str | None = None


@app.get("/versions")
async def versions() -> dict:
    import asyncio

    payload = await asyncio.to_thread(registry.list_versions)
    payload["worker_online"] = True
    return payload


@app.post("/rollback")
async def rollback(payload: RollbackRequest | None = None) -> dict:
    import asyncio

    from sqlalchemy import delete

    from app.models import PredictionCache

    if _training_active():
        raise HTTPException(status_code=409, detail="A training job is running; retry when it finishes")
    try:
        result = await asyncio.to_thread(registry.rollback, payload.version if payload else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    async with SessionLocal() as session:
        await session.execute(delete(PredictionCache))
        await session.commit()
    result["worker_online"] = True
    return result


@app.get("/models")
async def models() -> dict:
    async with SessionLocal() as session:
        rows = list(
            (
                await session.execute(select(ModelRun).order_by(ModelRun.started_at.desc()).limit(100))
            ).scalars()
        )
    return {
        "items": [
            {
                "id": row.id,
                "arch": row.arch,
                "horizon": row.horizon,
                "version": row.version,
                "universe": row.universe,
                "status": row.status,
                "device": row.device,
                "metrics": row.metrics_json,
                "artifact_path": row.artifact_path,
                "started_at": iso(row.started_at),
            }
            for row in rows
        ]
    }


def main() -> None:
    import uvicorn

    uvicorn.run(
        "app.ml.worker:app",
        host="127.0.0.1",
        port=settings.ml_worker_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
