"""Saved workspaces: named UI layouts (open tickers, panels, window bounds) per user."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import User, Workspace
from app.utils import iso, utcnow

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])

MAX_LAYOUT_BYTES = 64_000


def _check_layout(v: dict | None) -> dict | None:
    if v is not None and len(json.dumps(v)) > MAX_LAYOUT_BYTES:
        raise ValueError("layout too large")
    return v


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    layout: dict = Field(default_factory=dict)

    _layout = field_validator("layout")(_check_layout)


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    layout: dict | None = None

    _layout = field_validator("layout")(_check_layout)


def _out(w: Workspace) -> dict:
    return {"id": w.id, "name": w.name, "layout": w.layout_json or {},
            "created_at": iso(w.created_at), "updated_at": iso(w.updated_at)}


async def _get_owned(session: AsyncSession, user: User, workspace_id: int) -> Workspace:
    w = await session.get(Workspace, workspace_id)
    if w is None or w.user_id != user.id:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return w


@router.get("")
async def list_workspaces(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    rows = (
        await session.execute(select(Workspace).where(Workspace.user_id == user.id).order_by(Workspace.updated_at.desc()))
    ).scalars()
    items = [_out(w) for w in rows]
    return {"workspaces": items, "count": len(items)}


@router.post("", status_code=201)
async def create_workspace(payload: WorkspaceIn, user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict:
    w = Workspace(user_id=user.id, name=payload.name.strip(), layout_json=payload.layout)
    session.add(w)
    await session.commit()
    await session.refresh(w)
    return _out(w)


@router.patch("/{workspace_id}")
async def update_workspace(workspace_id: int, payload: WorkspacePatch, user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict:
    w = await _get_owned(session, user, workspace_id)
    if payload.name is not None:
        w.name = payload.name.strip()
    if payload.layout is not None:
        w.layout_json = payload.layout
    w.updated_at = utcnow()
    session.add(w)
    await session.commit()
    await session.refresh(w)
    return _out(w)


@router.delete("/{workspace_id}")
async def delete_workspace(workspace_id: int, user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict:
    w = await _get_owned(session, user, workspace_id)
    await session.delete(w)
    await session.commit()
    return {"ok": True, "id": workspace_id}
