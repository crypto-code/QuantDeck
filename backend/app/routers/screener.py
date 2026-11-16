from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import SavedScreen, User
from app.services import screener
from app.utils import iso, utcnow

router = APIRouter(tags=["screener"])


def _run(df, filters: Any):
    try:
        return screener.apply_filters(df, filters)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/market/screen/fields")
async def screen_fields(user: User = Depends(get_current_user)) -> dict:
    return {"fields": screener.FIELDS}


@router.post("/api/market/screen")
async def screen(
    filters: dict = Body(default_factory=dict),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    df = await screener.build_universe_frame(session)
    as_of = df.attrs.get("as_of")
    out = _run(df, filters)
    rows = screener.frame_to_rows(out)
    return {"rows": rows, "count": len(rows), "total": int(len(df)), "as_of": as_of}


@router.get("/api/market/screen.csv")
async def screen_csv(
    filters: str = Query(default=""),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    try:
        parsed = json.loads(filters) if filters.strip() else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="filters must be valid JSON") from exc
    df = await screener.build_universe_frame(session)
    rows = screener.frame_to_rows(_run(df, parsed))
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=screener.COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
    stamp = utcnow().strftime("%Y%m%d")
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="screen-{stamp}.csv"'},
    )


# ── saved screens ────────────────────────────────────────────────────────────


class ScreenCreate(BaseModel):
    name: str
    filters: dict = {}


class ScreenPatch(BaseModel):
    name: str | None = None
    filters: dict | None = None


def _validate_name(name: str) -> str:
    name = (name or "").strip()
    if not 1 <= len(name) <= 80:
        raise HTTPException(status_code=422, detail="name must be 1-80 characters")
    return name


def _validate_filters(filters: dict) -> dict:
    _run(screener.empty_frame(), filters)
    return filters


def _serialize(s: SavedScreen) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "filters": s.filters_json or {},
        "created_at": iso(s.created_at),
        "updated_at": iso(s.updated_at),
    }


async def _owned(session: AsyncSession, screen_id: int, user: User) -> SavedScreen:
    row = await session.get(SavedScreen, screen_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Screen not found")
    return row


@router.get("/api/screens")
async def list_screens(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rows = (
        await session.execute(
            select(SavedScreen).where(SavedScreen.user_id == user.id).order_by(SavedScreen.updated_at.desc())
        )
    ).scalars()
    screens = [_serialize(r) for r in rows]
    return {"screens": screens, "count": len(screens)}


@router.post("/api/screens")
async def create_screen(
    body: ScreenCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    row = SavedScreen(
        user_id=user.id,
        name=_validate_name(body.name),
        filters_json=_validate_filters(body.filters),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _serialize(row)


@router.patch("/api/screens/{screen_id}")
async def update_screen(
    screen_id: int,
    body: ScreenPatch,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    row = await _owned(session, screen_id, user)
    if body.name is not None:
        row.name = _validate_name(body.name)
    if body.filters is not None:
        row.filters_json = _validate_filters(body.filters)
    row.updated_at = utcnow()
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _serialize(row)


@router.delete("/api/screens/{screen_id}")
async def delete_screen(
    screen_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    row = await _owned(session, screen_id, user)
    await session.delete(row)
    await session.commit()
    return {"ok": True, "id": screen_id}
