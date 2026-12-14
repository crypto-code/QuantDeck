from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.ml.features import compute_features, technicals
from app.models import Insight, NewsItem, NewsSymbolMap, TickerSignalDaily
from app.services import bars, signals
from app.services.fundamentals import earnings_for
from app.services.news import latest_for_symbols
from app.services.predictions import get_prediction
from app.services.symbols import canonical
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

_refresh_tasks: dict[str, asyncio.Task] = {}


def _schedule_refresh(symbol: str) -> None:
    if symbol in _refresh_tasks and not _refresh_tasks[symbol].done():
        return

    async def _do() -> None:
        import app.services.insights as _m
        try:
            async with _m.SessionLocal() as s:
                await _m.build_insights(s, symbol, allow_prediction=True)
        except Exception as exc:
            log.debug("Background insight refresh failed for %s: %s", symbol, exc)
        finally:
            _refresh_tasks.pop(symbol, None)

    task = asyncio.create_task(_do())
    _refresh_tasks[symbol] = task
    task.add_done_callback(lambda _t: _refresh_tasks.pop(symbol, None))

STANCE_THRESHOLD = 0.22


def _clip(value: float, low: float = -1.0, high: float = 1.0) -> float:
    if value is None or not math.isfinite(value):
        return 0.0
    return float(max(low, min(high, value)))


def _feature(featured: pd.DataFrame, name: str, default: float = 0.0) -> float:
    try:
        value = float(pd.to_numeric(featured[name], errors="coerce").iloc[-1])
        return default if not math.isfinite(value) else value
    except Exception:
        return default


def _news_context(symbol: str, news_items: list[dict[str, Any]]) -> dict[str, Any]:
    if not news_items:
        return {
            "count": 0,
            "sentiment": 0.0,
            "positive": 0,
            "negative": 0,
            "neutral": 0,
            "top_headlines": [],
        }
    sentiments = [float(item.get("sentiment") or 0) for item in news_items]
    labels = [item.get("sentiment_label") for item in news_items]
    return {
        "count": len(news_items),
        "sentiment": round(float(np.mean(sentiments)), 4),
        "positive": labels.count("positive"),
        "negative": labels.count("negative"),
        "neutral": labels.count("neutral") + labels.count(None),
        "top_headlines": [
            {
                "headline": item["headline"],
                "source": item.get("source"),
                "url": item.get("url"),
                "published_at": item.get("published_at"),
                "sentiment": item.get("sentiment"),
            }
            for item in news_items[:5]
        ],
    }


async def _signal_history(session: AsyncSession, symbol: str, days: int = 60) -> list[dict[str, Any]]:
    cutoff = utcnow().date() - timedelta(days=days)
    rows = list(
        (
            await session.execute(
                select(TickerSignalDaily)
                .where(TickerSignalDaily.symbol == canonical(symbol), TickerSignalDaily.date >= cutoff)
                .order_by(TickerSignalDaily.date)
            )
        ).scalars()
    )
    return [
        {
            "date": str(row.date)[:10],
            "sentiment_mean": row.sentiment_mean,
            "news_count": row.news_count,
            "news_pulse": row.news_pulse,
            "novelty": row.novelty,
        }
        for row in rows
    ]


async def build_insights(
    session: AsyncSession,
    symbol: str,
    allow_prediction: bool = True,
) -> dict[str, Any]:
    symbol = canonical(symbol)
    frame = await bars.load_daily_frame(session, symbol, years=6)
    if frame.empty:
        return {"symbol": symbol, "available": False, "error": "No price history"}

    spy = await bars.load_daily_frame(session, "SPY", years=6)
    sig = await signals.load_signal_frame(session, symbol)
    featured = compute_features(frame, spy_df=spy, signal_df=sig)
    if featured.empty:
        return {"symbol": symbol, "available": False, "error": "Not enough history"}

    tech = technicals(frame)
    close = float(featured["close"].iloc[-1])
    ret_5 = _feature(featured, "ret_5")
    ret_20 = _feature(featured, "ret_20")
    vol = _feature(featured, "vol_20", 0.3)
    rsi = _feature(featured, "rsi_14", 0.5)
    sma20 = _feature(featured, "sma_20_ratio")
    sma50 = _feature(featured, "sma_50_ratio")
    macd = _feature(featured, "macd_hist_norm")
    news_sent = _feature(featured, "news_sent_ema_7")
    pulse = _feature(featured, "news_pulse")

    predictions: dict[str, Any] = {}
    for horizon in (1, 5, 10):
        remote = allow_prediction and horizon == 5
        predictions[str(horizon)] = await get_prediction(
            session, symbol, horizon, allow_remote=remote, featured=featured
        )

    forecast = predictions.get("5") or {}
    expected = float(forecast.get("expected_return") or 0.0)
    sigma_h = max(1e-4, vol * math.sqrt(5 / 252))

    trend_component = _clip(
        0.55 * _clip(sma20 / 0.15) + 0.25 * _clip(sma50 / 0.25) + 0.2 * _clip((rsi - 0.5) / 0.25)
    )
    momentum_component = _clip((0.5 * ret_20 + 0.5 * ret_5) / 0.12)
    news_component = _clip(0.75 * news_sent + 0.25 * _clip(pulse / 2))
    forecast_component = _clip(expected / (sigma_h * 2.0))
    technical_component = _clip(macd / 0.03)

    score = (
        0.32 * forecast_component
        + 0.24 * trend_component
        + 0.18 * momentum_component
        + 0.14 * news_component
        + 0.12 * technical_component
    )
    stance = "bullish" if score > STANCE_THRESHOLD else ("bearish" if score < -STANCE_THRESHOLD else "neutral")
    agreement = sum(
        1
        for component in (trend_component, momentum_component, news_component, forecast_component)
        if np.sign(component) == np.sign(score) and abs(component) > 0.05
    )
    confidence = _clip(
        0.35 + 0.12 * agreement + 0.3 * abs(score) + 0.2 * float(forecast.get("confidence") or 0.3),
        0.25,
        0.92,
    )

    news_items = await latest_for_symbols(session, [symbol], limit=10, days=14)
    news_context = _news_context(symbol, news_items)
    earnings = await earnings_for(session, symbol, limit=6)
    upcoming = next((item for item in earnings if item.get("upcoming")), None)

    thesis: list[str] = []
    risks: list[str] = []
    if sma20 > 0.01:
        thesis.append("Price is trading above its 20-day average, keeping short-term trend constructive.")
    elif sma20 < -0.01:
        risks.append("Price sits below its 20-day average, signalling short-term weakness.")
    if sma50 > 0.02 and sma20 > 0:
        thesis.append("Medium-term trend remains positive with the 50-day average rising.")
    if rsi > 0.7:
        risks.append("RSI is overbought; upside may be capped without consolidation.")
    elif rsi < 0.3:
        thesis.append("RSI is oversold and mean-reversion odds improve.")
    if news_component > 0.15:
        thesis.append("Recent news flow is net positive with above-average attention.")
    elif news_component < -0.15:
        risks.append("News sentiment is negative; headline risk is elevated.")
    if forecast.get("model_version", "").startswith("ensemble"):
        thesis.append(
            f"Model ensemble expects {expected * 100:.2f}% over 5 sessions "
            f"({forecast.get('direction', 'neutral')}, confidence {float(forecast.get('confidence') or 0) * 100:.0f}%)."
        )
    if vol > 0.45:
        risks.append(f"Realized volatility is elevated at {vol * 100:.0f}% annualized.")
    if upcoming:
        risks.append(f"Earnings scheduled for {upcoming['date']}; expect gap risk.")
    if tech.get("dist_52w_high") is not None and (tech.get("dist_52w_high") or 0) > -0.02:
        risks.append("Trading near 52-week highs; watch for resistance and profit-taking.")

    if not thesis:
        thesis.append("Signals are mixed; no strong directional edge at the moment.")
    if not risks:
        risks.append("Primary risk is a broad market drawdown affecting all correlated names.")

    payload = {
        "symbol": symbol,
        "available": True,
        "as_of": iso(utcnow()),
        "price": round(close, 4),
        "stance": stance,
        "score": round(float(score), 4),
        "confidence": round(float(confidence), 3),
        "components": {
            "forecast": round(forecast_component, 4),
            "trend": round(trend_component, 4),
            "momentum": round(momentum_component, 4),
            "news": round(news_component, 4),
            "technical": round(technical_component, 4),
        },
        "predictions": predictions,
        "technicals": tech,
        "news": news_context,
        "signals": await _signal_history(session, symbol),
        "earnings": earnings,
        "thesis": thesis[:5],
        "risks": risks[:5],
        "model_version": forecast.get("model_version", "baseline"),
    }

    row = await session.get(Insight, symbol)
    if row is None:
        row = Insight(symbol=symbol)
    row.as_of = utcnow()
    row.payload_json = payload
    session.add(row)
    await session.commit()
    return payload


async def get_insights(session: AsyncSession, symbol: str, refresh: bool = False) -> dict[str, Any]:
    symbol = canonical(symbol)
    row = await session.get(Insight, symbol)

    if refresh:
        return await build_insights(session, symbol, allow_prediction=True)

    if row is not None:
        if row.as_of > utcnow() - timedelta(hours=6):
            return row.payload_json
        # Stale: return immediately and schedule background rebuild
        _schedule_refresh(symbol)
        return row.payload_json

    # No row: build inline without remote (fast), then schedule full refresh
    payload = await build_insights(session, symbol, allow_prediction=False)
    _schedule_refresh(symbol)
    return payload
