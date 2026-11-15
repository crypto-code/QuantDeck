from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlmodel import select

from app.db import SessionLocal
from app.models import TrainingJob
from app.security import decode_access_token
from app.services import market_clock
from app.services.quote_hub import hub
from app.services.realtime import alert_hub
from app.services.symbols import canonical
from app.utils import iso

log = logging.getLogger(__name__)
router = APIRouter(tags=["stream"])


def _authorize(token: str) -> int | None:
    if not token:
        return None
    return decode_access_token(token)


@router.websocket("/ws/quotes")
async def ws_quotes(
    websocket: WebSocket,
    symbols: str = Query(default=""),
    token: str = Query(default=""),
) -> None:
    user_id = _authorize(token)
    if user_id is None:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    symbol_list = [canonical(s) for s in symbols.split(",") if s.strip()]
    await hub.register(websocket, symbol_list)
    try:
        await websocket.send_json(
            {"type": "market", "data": await market_clock.get_market_state()}
        )
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive_text(), timeout=25)
            except asyncio.TimeoutError:
                await websocket.send_json(
                    {"type": "market", "data": await market_clock.get_market_state()}
                )
                continue
            if message == "ping":
                await websocket.send_json({"type": "pong"})
            else:
                try:
                    import json

                    payload = json.loads(message)
                except Exception:
                    continue
                if payload.get("type") == "subscribe":
                    new_symbols = [canonical(s) for s in payload.get("symbols", [])]
                    await hub.unregister(websocket)
                    await hub.register(websocket, new_symbols)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # pragma: no cover
        log.debug("Quote WS closed: %s", exc)
    finally:
        await hub.unregister(websocket)


@router.websocket("/ws/alerts")
async def ws_alerts(websocket: WebSocket, token: str = Query(default="")) -> None:
    user_id = _authorize(token)
    if user_id is None:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    await alert_hub.register(websocket, user_id)
    try:
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=25)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        await alert_hub.unregister(websocket)


@router.websocket("/ws/training/{job_id}")
async def ws_training(
    websocket: WebSocket, job_id: str, token: str = Query(default="")
) -> None:
    if _authorize(token) is None:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    try:
        while True:
            async with SessionLocal() as session:
                job = await session.get(TrainingJob, job_id)
            if job is None:
                await websocket.send_json({"type": "error", "detail": "job not found"})
                break
            await websocket.send_json(
                {
                    "type": "training",
                    "data": {
                        "id": job.id,
                        "status": job.status,
                        "progress": job.progress,
                        "message": job.message,
                        "preset": job.preset,
                        "device": job.device,
                        "created_at": iso(job.created_at),
                        "started_at": iso(job.started_at),
                        "finished_at": iso(job.finished_at),
                    },
                }
            )
            if job.status in ("completed", "failed", "cancelled"):
                break
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # pragma: no cover
        log.debug("Training WS closed: %s", exc)
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
