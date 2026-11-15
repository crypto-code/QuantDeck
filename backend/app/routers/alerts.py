from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import AlertRule, User
from app.schemas import AlertRuleIn, AlertRuleUpdate
from app.services import alerts_service
from app.services.symbols import canonical
from app.utils import utcnow

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("")
async def list_alerts(
    limit: int = Query(default=40, ge=1, le=200),
    unread: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    return await alerts_service.list_alerts(session, user.id, limit=limit, unread_only=unread)


@router.post("/{alert_id}/read")
async def mark_read(
    alert_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    ok = await alerts_service.mark_alert_read(session, user.id, alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"ok": True}


@router.post("/read-all")
async def mark_all_read(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    count = await alerts_service.mark_all_alerts_read(session, user.id)
    return {"ok": True, "marked": count}


@router.get("/rules")
async def list_rules(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rows = list(
        (
            await session.execute(
                select(AlertRule).where(AlertRule.user_id == user.id).order_by(AlertRule.id)
            )
        ).scalars()
    )
    return {
        "items": [
            {
                "id": row.id,
                "symbol": row.symbol,
                "keywords": row.keywords,
                "min_severity": row.min_severity,
                "enabled": row.enabled,
            }
            for row in rows
        ]
    }


@router.post("/rules", status_code=201)
async def create_rule(
    payload: AlertRuleIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rule = AlertRule(
        user_id=user.id,
        symbol=canonical(payload.symbol) if payload.symbol else "",
        keywords=payload.keywords,
        min_severity=payload.min_severity,
        enabled=payload.enabled,
        created_at=utcnow(),
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return {
        "id": rule.id,
        "symbol": rule.symbol,
        "keywords": rule.keywords,
        "min_severity": rule.min_severity,
        "enabled": rule.enabled,
    }


@router.patch("/rules/{rule_id}")
async def update_rule(
    rule_id: int,
    payload: AlertRuleUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rule = await session.get(AlertRule, rule_id)
    if rule is None or rule.user_id != user.id:
        raise HTTPException(status_code=404, detail="Rule not found")
    if payload.symbol is not None:
        rule.symbol = canonical(payload.symbol) if payload.symbol else ""
    if payload.keywords is not None:
        rule.keywords = payload.keywords
    if payload.min_severity is not None:
        rule.min_severity = payload.min_severity
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    session.add(rule)
    await session.commit()
    return {"ok": True, "id": rule.id}


@router.delete("/rules/{rule_id}")
async def delete_rule(
    rule_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rule = await session.get(AlertRule, rule_id)
    if rule is None or rule.user_id != user.id:
        raise HTTPException(status_code=404, detail="Rule not found")
    await session.delete(rule)
    await session.commit()
    return {"ok": True}
