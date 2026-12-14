"""Daily mean-embedding feature block for ML training and serving.

Each article's 384-dim sentence-transformer embedding (all-MiniLM-L6-v2) is stored in
NewsItem.embedding_json.  This module aggregates those vectors to a daily mean per ticker
(grouped by available_at in ET timezone, respecting the point-in-time guard) and returns
a date-indexed DataFrame with 384 raw columns (`emb_raw_0` ... `emb_raw_383`).

The raw 384 columns are NOT added to EXTRA_FEATURE_GROUPS; instead, dataset.build_panel()
fits a PCA(32) on the training slice and replaces them with `emb_pc0` ... `emb_pc31` before
building the Panel.  predictor.py loads the fitted PCA from the artifact dir and applies
the same transform at serving time.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsItem, NewsSymbolMap
from app.services.signals import _et_date
from app.services.symbols import canonical

log = logging.getLogger(__name__)

EMB_DIM = 384
EMB_RAW_COLS = [f"emb_raw_{i}" for i in range(EMB_DIM)]


async def load_embedding_frame(
    session: AsyncSession,
    symbol: str,
    years: int = 6,
) -> pd.DataFrame:
    """Return date-indexed DataFrame of daily mean embeddings (384 dims) for `symbol`.

    Groups by ``date(available_at)`` in ET timezone.  Only 384-dim embeddings are used
    (256-dim fallback rows from the HashingVectorizer path are excluded).  Dates with no
    eligible articles have no row; the caller is expected to reindex and fill with NaN.
    Returns an empty DataFrame when no embeddings exist.
    """
    symbol = canonical(symbol)
    cutoff = datetime.utcnow() - timedelta(days=years * 365 + 30)

    rows = (
        await session.execute(
            select(NewsItem.available_at, NewsItem.embedding_json)
            .join(NewsSymbolMap, NewsSymbolMap.news_id == NewsItem.id)
            .where(
                NewsSymbolMap.symbol == symbol,
                NewsItem.available_at >= cutoff,
                NewsItem.embedding_json.is_not(None),
            )
            .order_by(NewsItem.available_at)
        )
    ).all()

    by_date: dict = {}
    for available_at, emb in rows:
        if emb and len(emb) == EMB_DIM and available_at:
            d = _et_date(available_at)
            by_date.setdefault(d, []).append(emb)

    if not by_date:
        return pd.DataFrame(columns=EMB_RAW_COLS)

    dates = sorted(by_date.keys())
    arrays = np.array([np.mean(by_date[d], axis=0) for d in dates], dtype=np.float32)
    return pd.DataFrame(arrays, index=pd.DatetimeIndex(dates), columns=EMB_RAW_COLS)
