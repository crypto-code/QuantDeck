from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.deps import get_current_user
from app.models import RefreshToken, User, UserSettings, WatchlistItem
from app.schemas import AuthResponse, LoginRequest, RegisterRequest
from app.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    refresh_expiry,
    verify_password,
)
from app.services.assets import ensure_ticker
from app.services.onboarding import start_onboarding
from app.utils import iso, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])

COOKIE = "alphascope_refresh"
COOKIE_PATH = "/api/auth"


def _user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "created_at": iso(user.created_at),
    }


async def _issue_tokens(session: AsyncSession, user: User, response: Response) -> AuthResponse:
    access, expires_in = create_access_token(user.id)
    raw_refresh, token_hash = new_refresh_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=refresh_expiry(),
        )
    )
    await session.commit()
    response.set_cookie(
        key=COOKIE,
        value=raw_refresh,
        max_age=settings.refresh_token_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.environment == "production",
        path=COOKIE_PATH,
    )
    return AuthResponse(access_token=access, expires_in=expires_in, user=_user_dict(user))


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    email = payload.email.lower().strip()
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip() or email.split("@")[0],
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)

    session.add(UserSettings(user_id=user.id, default_horizon=settings.default_horizon))
    for index, symbol in enumerate(["AAPL", "MSFT", "NVDA", "SPY"]):
        await ensure_ticker(session, symbol)
        session.add(
            WatchlistItem(
                user_id=user.id,
                symbol=symbol,
                is_favorite=index < 2,
                sort_order=index,
            )
        )
    await session.commit()

    for symbol in ["AAPL", "MSFT", "NVDA", "SPY"]:
        start_onboarding(symbol)

    return await _issue_tokens(session, user, response)


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    email = payload.email.lower().strip()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return await _issue_tokens(session, user, response)


@router.post("/refresh", response_model=AuthResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    raw = request.cookies.get(COOKIE)
    if not raw:
        raise HTTPException(status_code=401, detail="Missing refresh token")
    token_hash = hash_refresh_token(raw)
    token = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    ).scalar_one_or_none()
    if token is None or token.revoked or token.expires_at < utcnow():
        raise HTTPException(status_code=401, detail="Refresh token expired")
    user = await session.get(User, token.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    token.revoked = True
    session.add(token)
    await session.commit()
    return await _issue_tokens(session, user, response)


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict:
    raw = request.cookies.get(COOKIE)
    if raw:
        token = (
            await session.execute(
                select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw))
            )
        ).scalar_one_or_none()
        if token:
            token.revoked = True
            session.add(token)
            await session.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return {"ok": True}


@router.get("/me")
async def me(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    user_settings = await session.get(UserSettings, user.id)
    return {
        **_user_dict(user),
        "settings": {
            "theme": user_settings.theme if user_settings else "dark",
            "default_horizon": user_settings.default_horizon if user_settings else 5,
            "alert_prefs": user_settings.alert_prefs_json if user_settings else {},
        },
    }
