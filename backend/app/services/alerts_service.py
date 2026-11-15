from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertRule, NewsItem, NewsSymbolMap, User, WatchlistItem
from app.services.news import serialize_news
from app.services.realtime import alert_hub
from app.services.signals import severity_for
from app.services.symbols import canonical
from app.utils import iso

log = logging.getLogger(__name__)

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}


async def generate_alerts(session: AsyncSession, hours: int = 24) -> int:
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    users = list((await session.execute(select(User))).scalars())
    created = 0
    for user in users:
        watch_symbols = list(
            (
                await session.execute(
                    select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)
                )
            ).scalars()
        )
        if not watch_symbols:
            continue
        rules = list(
            (
                await session.execute(
                    select(AlertRule).where(AlertRule.user_id == user.id, AlertRule.enabled.is_(True))
                )
            ).scalars()
        )
        rule_symbols = {canonical(r.symbol) for r in rules if r.symbol}
        target_symbols = list(set(watch_symbols) | rule_symbols) if rules else watch_symbols
        min_severity = min(
            (r.min_severity for r in rules), key=lambda s: SEVERITY_RANK.get(s, 0), default="low"
        )
        keywords = [
            keyword.strip().lower()
            for rule in rules
            for keyword in (rule.keywords or "").split(",")
            if keyword.strip()
        ]

        news_rows = (
            await session.execute(
                select(NewsItem.id, NewsItem.symbol if False else NewsSymbolMap.symbol)
                .join(NewsSymbolMap, NewsSymbolMap.news_id == NewsItem.id)
                .where(
                    NewsSymbolMap.symbol.in_(target_symbols),
                    NewsItem.published_at >= cutoff,
                    NewsItem.sentiment.is_not(None),
                )
                .order_by(NewsItem.published_at.desc())
                .limit(100)
            )
        ).all()
        if not news_rows:
            continue
        paired_ids = list({news_id for news_id, _ in news_rows})
        existing = set(
            (
                await session.execute(
                    select(Alert.news_id).where(
                        Alert.user_id == user.id, Alert.news_id.in_(paired_ids)
                    )
                )
            ).scalars()
        )
        news_items = {
            item.id: item
            for item in (
                await session.execute(select(NewsItem).where(NewsItem.id.in_(paired_ids)))
            ).scalars()
        }

        seen_pairs: set[tuple[str, str]] = set()
        for news_id, symbol in news_rows:
            if news_id in existing or (news_id, symbol) in seen_pairs:
                continue
            item = news_items.get(news_id)
            if item is None:
                continue
            severity = severity_for(item)
            if SEVERITY_RANK.get(severity, 0) < SEVERITY_RANK.get(min_severity, 0):
                continue
            if keywords:
                haystack = f"{item.headline} {item.summary}".lower()
                if not any(keyword in haystack for keyword in keywords):
                    continue
            seen_pairs.add((news_id, symbol))
            alert = Alert(
                user_id=user.id,
                news_id=news_id,
                symbol=symbol,
                severity=severity,
                kind=f"news:{item.event_type}",
                message=f"{symbol}: {item.headline}",
                created_at=datetime.utcnow(),
            )
            session.add(alert)
            created += 1
            await session.flush()
            await alert_hub.broadcast(
                user.id,
                {
                    "id": alert.id,
                    "symbol": symbol,
                    "severity": severity,
                    "message": alert.message,
                    "news_id": news_id,
                    "headline": item.headline,
                    "url": item.url,
                    "sentiment": item.sentiment,
                    "event_type": item.event_type,
                    "created_at": iso(alert.created_at),
                },
            )
    await session.commit()
    return created


async def list_alerts(
    session: AsyncSession, user_id: int, limit: int = 40, unread_only: bool = False
) -> dict[str, Any]:
    query = select(Alert).where(Alert.user_id == user_id)
    if unread_only:
        query = query.where(Alert.read_at.is_(None))
    query = query.order_by(Alert.created_at.desc()).limit(limit)
    rows = list((await session.execute(query)).scalars())

    news_ids = [row.news_id for row in rows if row.news_id]
    news_map = {}
    if news_ids:
        news_map = {
            item.id: item
            for item in (
                await session.execute(select(NewsItem).where(NewsItem.id.in_(news_ids)))
            ).scalars()
        }
    items = []
    for row in rows:
        item = news_map.get(row.news_id) if row.news_id else None
        items.append(
            {
                "id": row.id,
                "symbol": row.symbol,
                "severity": row.severity,
                "kind": row.kind,
                "message": row.message,
                "news_id": row.news_id,
                "headline": item.headline if item else row.message,
                "url": item.url if item else "",
                "sentiment": item.sentiment if item else None,
                "event_type": item.event_type if item else None,
                "created_at": iso(row.created_at),
                "read": row.read_at is not None,
            }
        )
    unread = int(
        (
            await session.execute(
                select(func.count()).select_from(Alert).where(
                    Alert.user_id == user_id, Alert.read_at.is_(None)
                )
            )
        ).scalar_one()
    )
    return {"items": items, "unread": unread}


async def mark_alert_read(session: AsyncSession, user_id: int, alert_id: int) -> bool:
    alert = await session.get(Alert, alert_id)
    if alert is None or alert.user_id != user_id:
        return False
    alert.read_at = datetime.utcnow()
    session.add(alert)
    await session.commit()
    return True


async def mark_all_alerts_read(session: AsyncSession, user_id: int) -> int:
    rows = list(
        (
            await session.execute(
                select(Alert).where(Alert.user_id == user_id, Alert.read_at.is_(None))
            )
        ).scalars()
    )
    for row in rows:
        row.read_at = datetime.utcnow()
        session.add(row)
    await session.commit()
    return len(rows)
