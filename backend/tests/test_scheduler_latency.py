from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import models
from app.config import settings
from app.services import signals


def _news(
    news_id: str,
    symbol: str,
    published_at: datetime,
    *,
    sentiment: float | None = 0.2,
    embedding: list[float] | None = None,
) -> tuple[models.NewsItem, models.NewsSymbolMap]:
    item = models.NewsItem(
        id=news_id,
        headline=f"{symbol} headline {news_id}",
        summary="summary",
        source="reuters",
        published_at=published_at,
        sentiment=sentiment,
        sentiment_label="neutral",
        embedding_json=embedding,
    )
    return item, models.NewsSymbolMap(news_id=news_id, symbol=symbol)


async def _seed(session_factory, pairs) -> None:
    async with session_factory() as session:
        for item, link in pairs:
            session.add(item)
            session.add(link)
        await session.commit()


async def _signal_dates(session_factory, symbol: str) -> set[str]:
    async with session_factory() as session:
        rows = await session.execute(
            select(models.TickerSignalDaily.date).where(
                models.TickerSignalDaily.symbol == symbol
            )
        )
        return set(rows.scalars().all())


async def test_update_ticker_signals_preserves_history_outside_recomputed_window(
    session_factory,
) -> None:
    now = datetime.utcnow()
    await _seed(
        session_factory,
        [
            _news("n1", "AAPL", now - timedelta(days=6)),
            _news("n2", "AAPL", now - timedelta(days=4)),
        ],
    )
    async with session_factory() as session:
        assert await signals.update_ticker_signals(session, "AAPL", days=30) > 0

    async with session_factory() as session:
        session.add(
            models.TickerSignalDaily(symbol="AAPL", date="1999-01-04", sentiment_mean=0.9)
        )
        await session.commit()

    await _seed(session_factory, [_news("n3", "AAPL", now - timedelta(days=1), sentiment=0.6)])
    async with session_factory() as session:
        assert await signals.update_ticker_signals(session, "AAPL", days=30) > 0

    dates = await _signal_dates(session_factory, "AAPL")
    assert "1999-01-04" in dates
    assert len(dates) > 1


async def test_update_ticker_signals_without_payload_keeps_existing_rows(
    session_factory,
) -> None:
    async with session_factory() as session:
        session.add(
            models.TickerSignalDaily(symbol="MSFT", date="2020-01-02", sentiment_mean=0.5)
        )
        session.add(
            models.TickerSignalDaily(symbol="MSFT", date="2020-01-03", sentiment_mean=0.4)
        )
        await session.commit()

    async with session_factory() as session:
        written = await signals.update_ticker_signals(session, "MSFT", days=30)

    assert written == 0
    assert await _signal_dates(session_factory, "MSFT") == {"2020-01-02", "2020-01-03"}


async def test_update_ticker_signals_failure_keeps_existing_rows(
    session_factory, monkeypatch
) -> None:
    now = datetime.utcnow()
    await _seed(session_factory, [_news("f1", "AAPL", now - timedelta(days=2))])
    async with session_factory() as session:
        session.add(
            models.TickerSignalDaily(symbol="AAPL", date="1999-01-04", sentiment_mean=0.9)
        )
        await session.commit()

    def boom(_value):
        raise RuntimeError("boom")

    monkeypatch.setattr(signals, "_et_date", boom)
    async with session_factory() as session:
        with pytest.raises(RuntimeError):
            await signals.update_ticker_signals(session, "AAPL", days=30)
        await session.rollback()

    assert await _signal_dates(session_factory, "AAPL") == {"1999-01-04"}


async def test_update_ticker_anchors_correlates_exists_on_sqlite(session_factory) -> None:
    now = datetime.utcnow()
    embedding = [0.01] * 384
    await _seed(
        session_factory,
        [
            _news(f"anchor{i}", "AAPL", now - timedelta(days=i + 1), embedding=embedding)
            for i in range(3)
        ],
    )

    async with session_factory() as session:
        assert await signals.update_ticker_anchors(session, "AAPL") is True

    async with session_factory() as session:
        row = (
            (
                await session.execute(
                    select(models.TickerEmbeddingAnchor).where(
                        models.TickerEmbeddingAnchor.symbol == "AAPL"
                    )
                )
            )
            .scalars()
            .first()
        )
        assert row is not None
        assert len(row.anchor_json) == 384


async def test_score_pending_uses_configured_lookback(session_factory, monkeypatch) -> None:
    now = datetime.utcnow()
    await _seed(
        session_factory, [_news("p1", "AAPL", now - timedelta(hours=2), sentiment=None)]
    )

    class FakeEngine:
        async def score_async(self, texts):
            return [
                {"sentiment": 0.4, "label": "positive", "pos": 0.7, "neg": 0.1, "neu": 0.2}
                for _ in texts
            ]

        async def embed_async(self, texts):
            return [[0.02] * 384 for _ in texts]

    calls: list[tuple[str, int]] = []

    async def fake_update(session, symbol, days=180):
        calls.append((symbol, days))
        return 1

    async def fake_anchors(session, symbol):
        return True

    monkeypatch.setattr(signals, "engine", FakeEngine())
    monkeypatch.setattr(signals, "update_ticker_signals", fake_update)
    monkeypatch.setattr(signals, "update_ticker_anchors", fake_anchors)
    monkeypatch.setattr(settings, "news_signal_lookback_days", 777)

    async with session_factory() as session:
        affected = await signals.score_pending(session, limit=10)

    assert affected == ["AAPL"]
    assert calls == [("AAPL", 777)]


def test_cli_parser_includes_scheduler_subcommand() -> None:
    from app.cli import _build_parser

    assert _build_parser().parse_args(["scheduler"]).cmd == "scheduler"
