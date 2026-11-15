from __future__ import annotations

import logging
import threading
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
from app.ml.train import run_training_sync
from app.models import ModelRun, TrainingJob
from app.utils import iso, utcnow

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("alphascope.ml")

app = FastAPI(title="AlphaScope ML Worker", version="1.0")
_train_lock = threading.Lock()
_train_thread: threading.Thread | None = None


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


@app.on_event("startup")
async def startup() -> None:
    settings.ensure_dirs()
    await init_db()
    configure_threads(4)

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


@app.get("/")
async def root() -> dict:
    return {"service": "alphascope-ml", "status": "ok"}


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "device": device_report(),
        "training": bool(_train_thread and _train_thread.is_alive()),
        "model_dir": str(settings.model_dir),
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
    global _train_thread
    if _train_thread and _train_thread.is_alive():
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

    def _run() -> None:
        with _train_lock:
            try:
                run_training_sync(job_id, payload.model_dump())
            except Exception as exc:  # pragma: no cover
                log.exception("Training job %s failed", job_id)
            finally:
                registry.clear_cache()

    _train_thread = threading.Thread(target=_run, name=f"train-{job_id}", daemon=True)
    _train_thread.start()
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
