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

from app.config import settings
from app.models import NewsItem, NewsSymbolMap, TickerEmbeddingAnchor, TickerSignalDaily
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
        await update_ticker_signals(session, symbol, days=settings.news_signal_lookback_days)
        await update_ticker_anchors(session, symbol)
    return sorted(affected)


async def update_ticker_anchors(session: AsyncSession, symbol: str) -> bool:
    """Compute or refresh the embedding anchor for `symbol` from recent single-ticker articles.

    The anchor is the mean of embeddings from articles linked *only* to this symbol, so it
    represents the pure-topic profile of this ticker without noise from co-mentions.
    """
    cutoff = datetime.utcnow() - timedelta(days=30)
    from sqlalchemy import exists as sa_exists

    rows = (
        await session.execute(
            select(NewsItem.embedding_json)
            .join(NewsSymbolMap, NewsSymbolMap.news_id == NewsItem.id)
            .where(
                NewsSymbolMap.symbol == symbol,
                NewsItem.published_at >= cutoff,
                NewsItem.embedding_json.is_not(None),
                ~sa_exists(
                    select(NewsSymbolMap.news_id)
                    .where(
                        NewsSymbolMap.news_id == NewsItem.id,
                        NewsSymbolMap.symbol != symbol,
                    )
                    .correlate(NewsItem)
                ),
            )
            .limit(60)
        )
    ).all()

    embeddings = [r[0] for r in rows if r[0] and len(r[0]) == 384]
    if len(embeddings) < 3:
        return False

    anchor = np.mean(embeddings, axis=0).tolist()
    today = datetime.utcnow().date().isoformat()
    stmt = sqlite_insert(TickerEmbeddingAnchor).values(
        symbol=symbol, date=today, anchor_json=anchor, updated_at=datetime.utcnow()
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[TickerEmbeddingAnchor.symbol, TickerEmbeddingAnchor.date],
        set_={"anchor_json": stmt.excluded.anchor_json, "updated_at": stmt.excluded.updated_at},
    )
    await session.execute(stmt)
    await session.commit()
    return True


def _cosine_sim(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two equal-length L2-normalised vectors."""
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    denom = (np.linalg.norm(va) * np.linalg.norm(vb)) or 1.0
    return float(np.dot(va, vb) / denom)


def _softmax(values: list[float]) -> list[float]:
    exp = np.exp(np.asarray(values) - np.max(values))
    return (exp / exp.sum()).tolist()


def _et_date(dt: datetime):
    from zoneinfo import ZoneInfo

    return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("America/New_York")).date()


async def update_ticker_signals(session: AsyncSession, symbol: str, days: int = 180) -> int:
    symbol = canonical(symbol)
    cutoff = datetime.utcnow() - timedelta(days=days)
    rows = (
        await session.execute(
            select(
                NewsItem.id,
                NewsItem.published_at,
                NewsItem.available_at,
                NewsItem.sentiment,
                NewsItem.novelty,
                NewsItem.event_type,
                NewsItem.importance,
                NewsItem.embedding_json,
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

    # Collect article IDs and their embeddings for relevance weighting
    article_ids = [r[0] for r in rows]
    article_embs: dict[str, list[float]] = {r[0]: r[7] for r in rows if r[7] and len(r[7]) == 384}

    # For multi-ticker articles, load co-linked symbols
    all_links = (
        await session.execute(
            select(NewsSymbolMap.news_id, NewsSymbolMap.symbol).where(
                NewsSymbolMap.news_id.in_(article_ids),
                NewsSymbolMap.symbol != symbol,
            )
        )
    ).all()
    cosyms_by_article: dict[str, list[str]] = {}
    for news_id, cosym in all_links:
        cosyms_by_article.setdefault(news_id, []).append(cosym)

    # Load anchors for all co-linked symbols to compute relevance weights
    cosymbols_all = {s for syms in cosyms_by_article.values() for s in syms}
    anchors: dict[str, list[float]] = {}
    if cosymbols_all:
        anchor_rows = (
            await session.execute(
                select(TickerEmbeddingAnchor.symbol, TickerEmbeddingAnchor.anchor_json)
                .where(TickerEmbeddingAnchor.symbol.in_(list(cosymbols_all)))
                .order_by(TickerEmbeddingAnchor.date.desc())
            )
        ).all()
        seen: set[str] = set()
        for asym, aj in anchor_rows:
            if asym not in seen and aj and len(aj) == 384:
                anchors[asym] = aj
                seen.add(asym)

    # Load this symbol's own anchor for relevance computation
    own_anchor_row = (
        await session.execute(
            select(TickerEmbeddingAnchor.anchor_json)
            .where(TickerEmbeddingAnchor.symbol == symbol)
            .order_by(TickerEmbeddingAnchor.date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    own_anchor: list[float] | None = own_anchor_row if own_anchor_row and len(own_anchor_row) == 384 else None

    def _relevance_weight(news_id: str) -> float:
        """Weight ∈ (0,1] for how much this article belongs to `symbol` vs co-linked tickers."""
        cosyms = cosyms_by_article.get(news_id)
        if not cosyms:
            return 1.0  # single-ticker article: full weight
        emb = article_embs.get(news_id)
        # If we have embedding + anchor for this symbol and >=1 co-sym, use softmax over cosine sims
        if emb and own_anchor:
            all_syms = [symbol] + cosyms
            all_anchors = [own_anchor] + [anchors.get(s) for s in cosyms]
            sims = [_cosine_sim(emb, a) if a else 0.0 for a in all_anchors]
            weights = _softmax(sims)
            return float(weights[0])
        # Fallback: dilution weighting (1 / n_tickers)
        return 1.0 / (1 + len(cosyms))

    records = []
    for news_id, published_at, available_at, sentiment, novelty, event, importance, _emb in rows:
        effective = available_at or news_available_at(published_at)
        weight = _relevance_weight(news_id)
        records.append(
            {
                "date": _et_date(effective),
                "sentiment": float(sentiment or 0),
                "novelty": float(novelty or 0),
                "event": event or "general",
                "importance": float(importance or 0),
                "weight": weight,
            }
        )
    df = pd.DataFrame(records)
    # Weighted mean sentiment: Σ(weight x sentiment) / Σ(weight)
    grouped = df.groupby("date").apply(
        lambda g: pd.Series(
            {
                "sentiment_mean": float(np.average(g["sentiment"], weights=g["weight"])),
                "sentiment_dispersion": float(g["sentiment"].std(ddof=0)),
                "news_count": int(len(g)),
                "novelty": float(g["novelty"].mean()),
                "importance": float(g["importance"].mean()),
            }
        )
    ).reset_index(level=0, drop=False)
    grouped = grouped.set_index("date")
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
