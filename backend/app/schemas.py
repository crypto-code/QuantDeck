from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: dict[str, Any]


class UserProfile(BaseModel):
    id: int
    email: str
    display_name: str
    created_at: datetime | None = None
    settings: dict[str, Any] = Field(default_factory=dict)


class WatchlistAdd(BaseModel):
    symbol: str = Field(min_length=1, max_length=24)
    is_favorite: bool = False
    note: str = ""
    sort_order: int | None = None


class WatchlistUpdate(BaseModel):
    is_favorite: bool | None = None
    note: str | None = None
    sort_order: int | None = None


class SettingsUpdate(BaseModel):
    theme: str | None = None
    default_horizon: int | None = Field(default=None, ge=1, le=20)
    alert_prefs: dict[str, Any] | None = None


class AlertRuleIn(BaseModel):
    symbol: str = ""
    keywords: str = ""
    min_severity: Literal["low", "medium", "high"] = "low"
    enabled: bool = True


class AlertRuleUpdate(BaseModel):
    symbol: str | None = None
    keywords: str | None = None
    min_severity: Literal["low", "medium", "high"] | None = None
    enabled: bool | None = None


class TrainRequest(BaseModel):
    preset: Literal["fast", "standard", "deep"] = "standard"
    symbols: list[str] | None = None
    epochs: int | None = Field(default=None, ge=1, le=100)
    horizon: int = Field(default=5, ge=1, le=20)


class PredictionRequest(BaseModel):
    horizon: int = Field(default=5, ge=1, le=20)
    force: bool = False
