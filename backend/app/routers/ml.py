from __future__ import annotations

import asyncio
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
from app.utils import iso, utcnow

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
    tune_hyperparams: bool = False


class PredictRequest(BaseModel):
    symbol: str
    horizon: int = 5
    force: bool = False


# Last good worker health, so a slow/briefly unreachable worker doesn't blank the device info.
_last_health: dict = {}

ACTIVE_STATUSES = ("queued", "pending", "running")


async def _active_job(session: AsyncSession) -> TrainingJob | None:
    return (
        await session.execute(
            select(TrainingJob)
            .where(TrainingJob.status.in_(ACTIVE_STATUSES))
            .order_by(TrainingJob.created_at.desc())
            .limit(1)
        )
    ).scalars().first()


@router.get("/health")
async def worker_health(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{settings.ml_worker_url}/health")
            payload = {"online": resp.status_code == 200, "state": "online", **resp.json()}
            if payload.get("training"):
                payload["state"] = "training"
            if payload["online"]:
                _last_health.clear()
                _last_health.update(payload)
                _last_health["checked_at"] = iso(utcnow())
            return payload
    except Exception as exc:
        active = await _active_job(session)
        return {
            **{k: v for k, v in _last_health.items() if k in ("device", "model_dir", "model_version", "checked_at")},
            "online": False,
            # A running job means the worker is alive but saturated, not down.
            "state": "busy" if active is not None and active.status == "running" else "offline",
            "training": active is not None,
            "stale": bool(_last_health),
            "error": str(exc) or exc.__class__.__name__,
        }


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


def _duration(row: TrainingJob) -> float | None:
    if row.started_at and row.finished_at:
        return (row.finished_at - row.started_at).total_seconds()
    return None


def _run_signature(row: TrainingJob) -> tuple:
    params = row.params_json or {}
    return (row.preset, tuple(sorted(params.get("horizons") or [])), bool(params.get("symbols")))


async def _history(session: AsyncSession, rows: list[TrainingJob]) -> dict[tuple, list[float]]:
    """Durations of recent successful runs, keyed by (preset, horizons, custom symbols)."""
    if not any(r.status in ACTIVE_STATUSES for r in rows):
        return {}
    done = list(
        (
            await session.execute(
                select(TrainingJob)
                .where(TrainingJob.status == "done")
                .order_by(TrainingJob.finished_at.desc())
                .limit(50)
            )
        ).scalars()
    )
    history: dict[tuple, list[float]] = {}
    for row in done:
        duration = _duration(row)
        if duration:
            history.setdefault(_run_signature(row), []).append(duration)
    return history


def _job_payload(row: TrainingJob, history: dict[tuple, list[float]], *, params: bool = False) -> dict:
    from app.ml.eta import estimate_eta

    payload = {
        "id": row.id,
        "kind": row.kind,
        "preset": row.preset,
        "status": row.status,
        "progress": row.progress,
        "message": row.message,
        "device": row.device,
        "horizons": (row.params_json or {}).get("horizons") or [],
        "created_at": iso(row.created_at),
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
        "elapsed_seconds": None,
        "eta_seconds": None,
        "expected_total_seconds": None,
        "eta_basis": None,
    }
    if params:
        payload["params"] = row.params_json
    if row.status in ACTIVE_STATUSES:
        elapsed = (utcnow() - row.started_at).total_seconds() if row.started_at else 0.0
        payload["elapsed_seconds"] = round(elapsed)
        payload.update(estimate_eta(row.progress, elapsed, history.get(_run_signature(row))))
    elif (duration := _duration(row)) is not None:
        payload["elapsed_seconds"] = round(duration)
    return payload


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
    history = await _history(session, rows)
    return {"items": [_job_payload(row, history) for row in rows]}


@router.get("/jobs/{job_id}")
async def job(
    job_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    row = await session.get(TrainingJob, job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return _job_payload(row, await _history(session, [row]), params=True)


@router.get("/ensembles")
async def list_ensembles(user: User = Depends(get_current_user)) -> dict:
    items = []
    from app.ml import registry

    root = await asyncio.to_thread(registry.artifact_root)
    for path in sorted(root.glob("ensemble_h*.json")):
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


@router.get("/monitoring")
async def model_monitoring(session: AsyncSession = Depends(get_session)) -> dict:
    """Rolling IC and degradation status per horizon.

    ``source`` is "live" once >=30 logged predictions have realized (PredictionLog), otherwise
    "backtest" (test-slice stats from the ensemble json). Extra fields: n, ic_lower, coverage, psi.
    """
    from app.ml.monitoring import monitoring_report

    horizons_data = await monitoring_report(session)
    any_degraded = any(bool(h.get("degraded")) for h in horizons_data)
    return {
        "status": "degraded" if any_degraded else "ok",
        "horizons": horizons_data,
    }


class RollbackRequest(BaseModel):
    version: str | None = None


def _worker_unreachable(exc: Exception) -> bool:
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


@router.get("/versions")
async def list_versions(user: User = Depends(get_current_user)) -> dict:
    """Model versions on disk plus the current/previous pointers (worker view; local fallback)."""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{settings.ml_worker_url}/versions")
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        if not _worker_unreachable(exc):
            raise HTTPException(status_code=503, detail=f"ML worker error: {exc}") from exc
    from app.ml import registry

    payload = await asyncio.to_thread(registry.list_versions)
    payload["worker_online"] = False
    return payload


@router.get("/feature-importance")
async def feature_importance(
    horizon: int = 5,
    user: User = Depends(get_current_user),
) -> dict:
    """Blended feature importance for a horizon from the latest ensemble JSON."""
    from app.ml import registry
    meta = await asyncio.to_thread(registry.ensemble_meta, horizon)
    if meta is None:
        return {"horizon": horizon, "feature_importance": {}}
    return {"horizon": horizon, "feature_importance": meta.get("feature_importance") or {}}


@router.get("/ticker/{symbol}/history")
async def prediction_history(
    symbol: str,
    horizon: int = 5,
    n: int = 20,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    """Last N PredictionLog rows for a symbol/horizon, including drivers and realized returns."""
    from sqlalchemy import select as sa_select
    from app.models import PredictionLog
    rows = (
        await session.execute(
            sa_select(PredictionLog)
            .where(PredictionLog.symbol == symbol.upper(), PredictionLog.horizon == horizon)
            .order_by(PredictionLog.as_of.desc())
            .limit(n)
        )
    ).scalars().all()
    return {
        "symbol": symbol.upper(),
        "horizon": horizon,
        "history": [
            {
                "as_of": r.as_of,
                "expected_return": r.expected_return,
                "q10": r.q10,
                "q90": r.q90,
                "realized_return": r.realized_return,
                "drivers": r.drivers_json or [],
            }
            for r in rows
        ],
    }


@router.post("/rollback")
async def rollback(
    payload: RollbackRequest | None = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    """Point the live model at ``version`` (default: the previous one) and drop cached predictions."""
    from sqlalchemy import delete

    from app.models import PredictionCache

    body = {"version": payload.version if payload else None}
    result: dict | None = None
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{settings.ml_worker_url}/rollback", json=body)
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            result = resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        if not _worker_unreachable(exc):
            raise HTTPException(status_code=503, detail=f"ML worker error: {exc}") from exc
    if result is None:
        # Worker offline: switch the pointer on disk; the worker re-resolves current.json on next load.
        from app.ml import registry

        try:
            result = await asyncio.to_thread(registry.rollback, body["version"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        result["worker_online"] = False
    else:
        from app.ml import registry

        registry.clear_cache()
    await session.execute(delete(PredictionCache))
    await session.commit()
    return result
