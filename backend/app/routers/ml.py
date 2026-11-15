from __future__ import annotations

import json

import httpx
from fastapi import APIRouter, Depends, HTTPException
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.deps import get_current_user
from app.models import ModelRun, TrainingJob, User
from app.utils import iso

router = APIRouter(prefix="/api/ml", tags=["ml"])


class TrainRequest(BaseModel):
    preset: str = "fast"
    symbols: list[str] | None = None
    horizons: list[int] = Field(default_factory=lambda: [1, 5, 10])
    epochs: int | None = None
    window: int | None = None
    batch_size: int | None = None
    include_chronos: bool | None = None
    target: Literal["absolute", "rank", "excess"] = "absolute"
    include_torch: bool | None = None
    device: str = "auto"


class PredictRequest(BaseModel):
    symbol: str
    horizon: int = 5
    force: bool = False


@router.get("/health")
async def worker_health(user: User = Depends(get_current_user)) -> dict:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{settings.ml_worker_url}/health")
            return {"online": resp.status_code == 200, **resp.json()}
    except Exception as exc:
        return {"online": False, "error": str(exc)}


@router.post("/train", status_code=202)
async def start_training(
    payload: TrainRequest,
    user: User = Depends(get_current_user),
) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{settings.ml_worker_url}/train", json=payload.model_dump())
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"ML worker offline: {exc}") from exc


@router.get("/jobs")
async def list_jobs(
    limit: int = 25,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rows = list(
        (
            await session.execute(
                select(TrainingJob).order_by(TrainingJob.created_at.desc()).limit(limit)
            )
        ).scalars()
    )
    return {
        "items": [
            {
                "id": row.id,
                "kind": row.kind,
                "preset": row.preset,
                "status": row.status,
                "progress": row.progress,
                "message": row.message,
                "device": row.device,
                "created_at": iso(row.created_at),
                "started_at": iso(row.started_at),
                "finished_at": iso(row.finished_at),
            }
            for row in rows
        ]
    }


@router.get("/jobs/{job_id}")
async def job(
    job_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    row = await session.get(TrainingJob, job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "id": row.id,
        "kind": row.kind,
        "preset": row.preset,
        "status": row.status,
        "progress": row.progress,
        "message": row.message,
        "device": row.device,
        "params": row.params_json,
        "created_at": iso(row.created_at),
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
    }


@router.get("/ensembles")
async def list_ensembles(user: User = Depends(get_current_user)) -> dict:
    items = []
    for path in sorted(settings.model_dir.glob("ensemble_h*.json")):
        try:
            payload = json.loads(path.read_text())
        except Exception:
            continue
        payload["file"] = path.name
        items.append(payload)
    items.sort(key=lambda item: int(item.get("horizon") or 0))
    return {"items": items}


@router.get("/models")
async def list_models(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rows = list(
        (
            await session.execute(
                select(ModelRun).order_by(ModelRun.started_at.desc()).limit(100)
            )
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
                "started_at": iso(row.started_at),
            }
            for row in rows
        ]
    }


@router.post("/predict")
async def predict(
    payload: PredictRequest,
    user: User = Depends(get_current_user),
) -> dict:
    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            resp = await client.post(
                f"{settings.ml_worker_url}/predict",
                json={"symbol": payload.symbol, "horizon": payload.horizon, "force": payload.force},
            )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"ML worker offline: {exc}") from exc
