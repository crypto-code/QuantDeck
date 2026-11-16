"""Training status UX: ETA estimates, worker health fallback, stale-job reconciliation."""
from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from app import models
from app.ml.eta import estimate_eta
from app.utils import utcnow


# ── ETA ──────────────────────────────────────────────────────────────────────

def test_eta_nothing_to_go_on():
    assert estimate_eta(1, 10, [])["eta_seconds"] is None


def test_eta_history_only_early():
    out = estimate_eta(1, 20, [3600, 3000, 3300])
    assert out["eta_basis"] == "history" and out["expected_total_seconds"] == 3300
    assert out["eta_seconds"] == 3280


def test_eta_progress_only():
    out = estimate_eta(50, 600, None)
    assert out["eta_basis"] == "progress" and out["eta_seconds"] == 600


def test_eta_blend_trusts_progress_more_later():
    early = estimate_eta(10, 600, [3600])  # rate says 6000 total, history 3600
    late = estimate_eta(90, 3240, [7200])  # rate says 3600 total, history 7200
    assert early["eta_basis"] == late["eta_basis"] == "blended"
    assert 3600 < early["expected_total_seconds"] < 4000
    assert late["expected_total_seconds"] < 4100


def test_eta_never_negative_when_overrunning():
    out = estimate_eta(5, 5000, [1000])
    assert out["eta_seconds"] >= 0


# ── API ──────────────────────────────────────────────────────────────────────

async def _add_job(session_factory, **fields) -> str:
    async with session_factory() as session:
        job = models.TrainingJob(**fields)
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job.id


async def test_jobs_include_eta_from_history(client, session_factory):
    now = utcnow()
    params = {"horizons": [1, 5, 10]}
    await _add_job(
        session_factory, preset="standard", status="done", params_json=params, progress=100,
        created_at=now - timedelta(days=1), started_at=now - timedelta(days=1),
        finished_at=now - timedelta(days=1) + timedelta(minutes=60),
    )
    job_id = await _add_job(
        session_factory, preset="standard", status="running", params_json=params, progress=1,
        created_at=now - timedelta(minutes=10), started_at=now - timedelta(minutes=10),
    )
    resp = await client.get("/api/ml/jobs")
    item = next(i for i in resp.json()["items"] if i["id"] == job_id)
    assert item["eta_basis"] == "history"
    assert 2900 <= item["eta_seconds"] <= 3000 and item["elapsed_seconds"] >= 599
    assert item["horizons"] == [1, 5, 10]
    done = next(i for i in resp.json()["items"] if i["status"] == "done")
    assert done["elapsed_seconds"] == 3600 and done["eta_seconds"] is None

    detail = (await client.get(f"/api/ml/jobs/{job_id}")).json()
    assert detail["eta_seconds"] is not None and detail["params"] == params


async def test_health_reports_busy_when_worker_unreachable_during_training(client, session_factory, monkeypatch):
    from app.routers import ml as ml_router

    class Down:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(ml_router.httpx, "AsyncClient", Down)
    ml_router._last_health.clear()
    ml_router._last_health.update({"device": {"device": "mps"}, "model_version": "v1"})

    body = (await client.get("/api/ml/health")).json()
    assert body["online"] is False and body["state"] == "offline"
    assert body["device"]["device"] == "mps"  # last known, not "unknown"

    await _add_job(session_factory, preset="standard", status="running", started_at=utcnow(), progress=40)
    body = (await client.get("/api/ml/health")).json()
    assert body["state"] == "busy" and body["training"] is True


async def test_worker_reconciles_stale_jobs(session_factory, monkeypatch):
    from app.ml import worker

    monkeypatch.setattr(worker, "SessionLocal", session_factory)
    stale = await _add_job(session_factory, preset="fast", status="running", progress=20, started_at=utcnow())
    done = await _add_job(session_factory, preset="fast", status="done", progress=100)
    await worker._reconcile_stale_jobs()
    async with session_factory() as session:
        assert (await session.get(models.TrainingJob, stale)).status == "failed"
        assert "Interrupted" in (await session.get(models.TrainingJob, stale)).message
        assert (await session.get(models.TrainingJob, done)).status == "done"
