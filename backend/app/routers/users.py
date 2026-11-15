from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import User, UserSettings
from app.schemas import SettingsUpdate
from app.utils import utcnow

router = APIRouter(prefix="/api/users", tags=["users"])


@router.patch("/me/settings")
async def update_settings(
    payload: SettingsUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    settings_row = await session.get(UserSettings, user.id)
    if settings_row is None:
        settings_row = UserSettings(user_id=user.id)
    if payload.theme is not None:
        settings_row.theme = payload.theme
    if payload.default_horizon is not None:
        settings_row.default_horizon = payload.default_horizon
    if payload.alert_prefs is not None:
        settings_row.alert_prefs_json = payload.alert_prefs
    settings_row.updated_at = utcnow()
    session.add(settings_row)
    await session.commit()
    return {
        "theme": settings_row.theme,
        "default_horizon": settings_row.default_horizon,
        "alert_prefs": settings_row.alert_prefs_json,
    }


@router.get("/me/settings")
async def get_settings(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id)
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return {
        "theme": row.theme,
        "default_horizon": row.default_horizon,
        "alert_prefs": row.alert_prefs_json,
    }
