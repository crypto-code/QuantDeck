from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsItem, NewsSymbolMap, TickerSignalDaily
from app.services.market_clock import news_available_at
from app.services.sentiment import engine
from app.services.symbols import canonical

log = logging.getLogger(__name__)

SOURCE_WEIGHTS = {
    "reuters": 0.95,
    "bloomberg": 0.95,
    "the wall street journal": 0.92,
    "wsj": 0.92,
    "barron's": 0.85,
    "financial times": 0.88,
    "cnbc": 0.8,
    "marketwatch": 0.76,
    "yahoo finance": 0.7,
    "seeking alpha": 0.62,
    "benzinga": 0.66,
    "zacks": 0.62,
    "investor's business daily": 0.7,
    "motley fool": 0.52,
    "business wire": 0.6,
    "pr newswire": 0.6,
    "globenewswire": 0.58,
}

EVENT_PATTERNS: list[tuple[str, list[str]]] = [
    ("earnings", [r"\bearnings\b", r"\bquarterly (results|profit)", r"\bq[1-4] (results|earnings)", r"\beps\b", r"\bfiscal (year|quarter)\b", r"\bbeats? estimates?\b"]),
    ("ma", [r"\bmerger\b", r"\bacquisition\b", r"\bacquire", r"\btakeover\b", r"\bstake\b", r"\bbuyout\b", r"\bdeal to buy\b"]),
    ("legal", [r"\blawsuit\b", r"\bsec (investigation|probe)\b", r"\bprobe\b", r"\bantitrust\b", r"\bsettlement\b", r"\bsubpoena\b", r"\bfraud\b", r"\bclass action\b"]),
    ("rating", [r"\bupgrade", r"\bdowngrade", r"\bprice target\b", r"\binitiated coverage\b", r"\boutperform\b", r"\bunderperform\b", r"\banalyst\b"]),
    ("guidance", [r"\bguidance\b", r"\boutlook\b", r"\bforecast\b", r"\braises? (its )?(forecast|outlook)\b", r"\bcuts? (its )?(forecast|outlook)\b"]),
    ("product", [r"\blaunch", r"\bunveil", r"\bnew product\b", r"\bpartnership\b", r"\bcontract\b", r"\bai chip\b", r"\bdata center\b"]),
    ("macro", [r"\bfed\b", r"\binflation\b", r"\bcpi\b", r"\btariff", r"\bjobs report\b", r"\brate (cut|hike)\b", r"\btreasury yield", r"\brecession\b"]),
]

EVENT_WEIGHT = {
    "earnings": 0.95,
    "ma": 0.9,
    "legal": 0.85,
    "rating": 0.8,
    "guidance": 0.8,
    "product": 0.65,
    "macro": 0.6,
    "general": 0.45,
}


def classify_event(text: str) -> str:
    lowered = text.lower()
    for event, patterns in EVENT_PATTERNS:
        for pattern in patterns:
            import re

            if re.search(pattern, lowered):
                return event
    return "general"


def source_weight(source: str) -> float:
    return SOURCE_WEIGHTS.get((source or "").strip().lower(), 0.55)


def compute_novelty(embedding: list[float], previous: list[list[float]]) -> float:
    if not embedding or not previous:
        return 1.0
    current = np.asarray(embedding, dtype=np.float32)
    norm = np.linalg.norm(current)
    if norm == 0:
        return 0.5
    similarity = 0.0
    for candidate in previous:
        vec = np.asarray(candidate, dtype=np.float32)
        denom = norm * np.linalg.norm(vec)
        if denom == 0:
            continue
        similarity = max(similarity, float(np.dot(current, vec) / denom))
    return float(max(0.0, min(1.0, 1.0 - similarity)))


def importance_score(
    sentiment: float, novelty: float, credibility: float, event: str, published_at: datetime
) -> float:
    age_hours = max(0.0, (datetime.utcnow() - published_at).total_seconds() / 3600)
    recency = math.exp(-age_hours / 48)
    return float(
        0.35 * min(1.0, abs(sentiment) + 0.15)
        + 0.2 * credibility
        + 0.2 * recency
        + 0.1 * novelty
        + 0.15 * EVENT_WEIGHT.get(event, 0.45)
    )


def severity_for(news: NewsItem) -> str:
    score = news.importance or 0.0
    magnitude = abs(news.sentiment or 0.0)
    if (score >= 0.68 and magnitude >= 0.55) or (news.event_type in ("earnings", "ma", "legal") and score >= 0.72):
        return "high"
    if score >= 0.55 or magnitude >= 0.4:
        return "medium"
    return "low"


async def score_pending(session: AsyncSession, limit: int = 80) -> list[str]:
    pending = list(
        (
            await session.execute(
                select(NewsItem)
                .where(NewsItem.sentiment.is_(None))
                .order_by(NewsItem.published_at.desc())
                .limit(limit)
            )
        ).scalars()
    )
    if not pending:
        return []

    texts = [f"{item.headline}. {item.summary[:500]}" for item in pending]
    scores = await engine.score_async(texts)
    embeddings = await engine.embed_async(texts)

    symbol_pairs = list(
        (
            await session.execute(
                select(NewsSymbolMap.news_id, NewsSymbolMap.symbol).where(
                    NewsSymbolMap.news_id.in_([item.id for item in pending])
                )
            )
        ).all()
    )
    news_symbols: dict[str, list[str]] = {}
    for news_id, symbol in symbol_pairs:
        news_symbols.setdefault(news_id, []).append(symbol)

    all_symbols = {s for symbols in news_symbols.values() for s in symbols}
    history: dict[str, list[list[float]]] = {s: [] for s in all_symbols}
    if all_symbols:
        cutoff = datetime.utcnow() - timedelta(days=30)
        recent = await session.execute(
            select(NewsSymbolMap.symbol, NewsItem.embedding_json)
            .join(NewsItem, NewsItem.id == NewsSymbolMap.news_id)
            .where(
                NewsSymbolMap.symbol.in_(list(all_symbols)),
                NewsItem.published_at >= cutoff,
                NewsItem.embedding_json.is_not(None),
            )
            .order_by(NewsItem.published_at.desc())
            .limit(800)
        )
        for symbol, embedding in recent.all():
            if embedding:
                history.setdefault(symbol, []).append(embedding)

    affected: set[str] = set()
    for index, item in enumerate(pending):
        score = scores[index] if index < len(scores) else {"sentiment": 0, "label": "neutral", "pos": 0, "neg": 0, "neu": 1}
        embedding = embeddings[index] if index < len(embeddings) else []
        symbols = news_symbols.get(item.id, [])
        previous: list[list[float]] = []
        for symbol in symbols:
            previous.extend(history.get(symbol, [])[:120])
        novelty = compute_novelty(embedding, previous)
        event = classify_event(f"{item.headline} {item.summary}")
        credibility = source_weight(item.source)
        importance = importance_score(
            score["sentiment"], novelty, credibility, event, item.published_at
        )
        item.sentiment = float(score["sentiment"])
        item.sentiment_label = str(score["label"])
        item.sentiment_pos = float(score.get("pos", 0))
        item.sentiment_neg = float(score.get("neg", 0))
        item.sentiment_neu = float(score.get("neu", 0))
        item.novelty = novelty
        item.event_type = event
        item.importance = importance
        item.embedding_json = embedding
        if item.available_at is None:
            item.available_at = news_available_at(item.published_at)
        session.add(item)
        affected.update(symbols)
        for symbol in symbols:
            history.setdefault(symbol, []).append(embedding)

    await session.commit()
    for symbol in affected:
        await update_ticker_signals(session, symbol)
    return sorted(affected)


def _et_date(dt: datetime):
    from zoneinfo import ZoneInfo

    return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("America/New_York")).date()


async def update_ticker_signals(session: AsyncSession, symbol: str, days: int = 180) -> int:
    symbol = canonical(symbol)
    cutoff = datetime.utcnow() - timedelta(days=days)
    await session.execute(delete(TickerSignalDaily).where(TickerSignalDaily.symbol == symbol))
    await session.commit()
    rows = (
        await session.execute(
            select(
                NewsItem.published_at,
                NewsItem.available_at,
                NewsItem.sentiment,
                NewsItem.novelty,
                NewsItem.event_type,
                NewsItem.importance,
            )
            .join(NewsSymbolMap, NewsSymbolMap.news_id == NewsItem.id)
            .where(
                NewsSymbolMap.symbol == symbol,
                NewsItem.published_at >= cutoff,
                NewsItem.sentiment.is_not(None),
            )
            .order_by(NewsItem.published_at)
        )
    ).all()
    if not rows:
        return 0

    records = []
    for published_at, available_at, sentiment, novelty, event, importance in rows:
        effective = available_at or news_available_at(published_at)
        records.append(
            {
                "date": _et_date(effective),
                "sentiment": float(sentiment or 0),
                "novelty": float(novelty or 0),
                "event": event or "general",
                "importance": float(importance or 0),
            }
        )
    df = pd.DataFrame(records)
    grouped = df.groupby("date").agg(
        sentiment_mean=("sentiment", "mean"),
        sentiment_dispersion=("sentiment", "std"),
        news_count=("sentiment", "size"),
        novelty=("novelty", "mean"),
        importance=("importance", "mean"),
    )
    grouped["sentiment_dispersion"] = grouped["sentiment_dispersion"].fillna(0.0)
    grouped = grouped.sort_index()

    grouped["sentiment_ema_3"] = grouped["sentiment_mean"].ewm(span=3, adjust=False).mean()
    grouped["sentiment_ema_7"] = grouped["sentiment_mean"].ewm(span=7, adjust=False).mean()
    rolling_mean = grouped["news_count"].rolling(20, min_periods=3).mean()
    rolling_std = grouped["news_count"].rolling(20, min_periods=3).std().replace(0, np.nan)
    grouped["news_volume_z"] = ((grouped["news_count"] - rolling_mean) / rolling_std).fillna(0.0)

    sent_z = (
        (grouped["sentiment_ema_3"] - grouped["sentiment_ema_3"].rolling(20, min_periods=3).mean())
        / grouped["sentiment_ema_3"].rolling(20, min_periods=3).std().replace(0, np.nan)
    ).fillna(0.0)
    vol_z = grouped["news_volume_z"].clip(-3, 3)
    grouped["news_pulse"] = (0.5 * sent_z.clip(-3, 3) + 0.3 * vol_z + 0.2 * grouped["novelty"]).clip(-3, 3)

    event_flags: dict[Any, dict[str, int]] = {}
    for date_value, group in df.groupby("date"):
        flags = {"earnings": 0, "rating": 0, "ma": 0, "legal": 0, "guidance": 0, "product": 0, "macro": 0}
        for event in group["event"]:
            if event in flags:
                flags[event] = 1
        event_flags[date_value] = flags

    payload = []
    for date_value, row in grouped.tail(days).iterrows():
        payload.append(
            {
                "symbol": symbol,
                "date": date_value.isoformat(),
                "sentiment_mean": float(row["sentiment_mean"]),
                "sentiment_ema_3": float(row["sentiment_ema_3"]),
                "sentiment_ema_7": float(row["sentiment_ema_7"]),
                "sentiment_dispersion": float(row["sentiment_dispersion"]),
                "news_count": int(row["news_count"]),
                "news_volume_z": float(row["news_volume_z"]),
                "novelty": float(row["novelty"]),
                "news_pulse": float(row["news_pulse"]),
                "event_flags_json": event_flags.get(date_value, {}),
                "updated_at": datetime.utcnow(),
            }
        )
    if payload:
        stmt = sqlite_insert(TickerSignalDaily).values(payload)
        stmt = stmt.on_conflict_do_update(
            index_elements=[TickerSignalDaily.symbol, TickerSignalDaily.date],
            set_={
                k: getattr(stmt.excluded, k)
                for k in payload[0]
                if k not in ("symbol", "date")
            },
        )
        await session.execute(stmt)
        await session.commit()
    return len(payload)


async def load_signal_frame(session: AsyncSession, symbol: str) -> pd.DataFrame:
    rows = (
        await session.execute(
            select(TickerSignalDaily)
            .where(TickerSignalDaily.symbol == canonical(symbol))
            .order_by(TickerSignalDaily.date)
        )
    ).scalars()
    records = []
    for row in rows:
        records.append(
            {
                "date": row.date,
                "sentiment_mean": row.sentiment_mean,
                "sentiment_ema_3": row.sentiment_ema_3,
                "sentiment_ema_7": row.sentiment_ema_7,
                "sentiment_dispersion": row.sentiment_dispersion,
                "news_count": row.news_count,
                "news_volume_z": row.news_volume_z,
                "novelty": row.novelty,
                "news_pulse": row.news_pulse,
                "event_flags_json": row.event_flags_json,
            }
        )
    if not records:
        return pd.DataFrame()
    frame = pd.DataFrame(records)
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    return frame.set_index("date").sort_index()


async def purge_old(session: AsyncSession, days: int = 400) -> int:
    cutoff = datetime.utcnow() - timedelta(days=days)
    result = await session.execute(delete(NewsItem).where(NewsItem.published_at < cutoff))
    await session.commit()
    return int(result.rowcount or 0)
