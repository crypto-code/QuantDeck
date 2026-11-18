from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, JSON, String, Text, UniqueConstraint, Index
from sqlmodel import Field, SQLModel

from app.utils import utcnow


def _uuid() -> str:
    return uuid.uuid4().hex


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(sa_column=Column(String(320), unique=True, index=True, nullable=False))
    password_hash: str = Field(sa_column=Column(String(255), nullable=False))
    display_name: str = Field(default="", max_length=120)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime, nullable=False))


class RefreshToken(SQLModel, table=True):
    __tablename__ = "refresh_tokens"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    token_hash: str = Field(sa_column=Column(String(128), unique=True, index=True))
    expires_at: datetime = Field(sa_column=Column(DateTime, nullable=False))
    revoked: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class UserSettings(SQLModel, table=True):
    __tablename__ = "user_settings"

    user_id: int = Field(foreign_key="users.id", primary_key=True)
    theme: str = Field(default="dark")
    default_horizon: int = Field(default=5)
    alert_prefs_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    extra_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class Ticker(SQLModel, table=True):
    __tablename__ = "tickers"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    name: str = Field(default="", sa_column=Column(String(255)))
    exchange: str = Field(default="", sa_column=Column(String(64)))
    asset_class: str = Field(default="us_equity", sa_column=Column(String(32)))
    sector: str = Field(default="", sa_column=Column(String(120)))
    industry: str = Field(default="", sa_column=Column(String(160)))
    logo: str = Field(default="", sa_column=Column(String(512)))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class FundamentalSnapshot(SQLModel, table=True):
    __tablename__ = "fundamental_snapshots"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    as_of: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    source: str = Field(default="", sa_column=Column(String(120)))
    payload_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    earnings_json: list = Field(default_factory=list, sa_column=Column(JSON))
    stale_after: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    error: str = Field(default="", sa_column=Column(Text))


class WatchlistItem(SQLModel, table=True):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_watchlist_user_symbol"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    symbol: str = Field(sa_column=Column(String(24), nullable=False, index=True))
    is_favorite: bool = Field(default=False)
    sort_order: int = Field(default=0)
    note: str = Field(default="", sa_column=Column(Text))
    added_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class Bar(SQLModel, table=True):
    __tablename__ = "bars"
    __table_args__ = (Index("ix_bars_symbol_tf_ts", "symbol", "timeframe", "ts"),)

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    timeframe: str = Field(sa_column=Column(String(12), primary_key=True))
    ts: datetime = Field(sa_column=Column(DateTime, primary_key=True))
    open: float = Field(default=0.0)
    high: float = Field(default=0.0)
    low: float = Field(default=0.0)
    close: float = Field(default=0.0)
    volume: float = Field(default=0.0)
    source: str = Field(default="yfinance", sa_column=Column(String(32)))
    ingested_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class QuoteCache(SQLModel, table=True):
    __tablename__ = "quotes_cache"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    price: float = Field(default=0.0)
    change: float = Field(default=0.0)
    change_pct: float = Field(default=0.0)
    prev_close: float = Field(default=0.0)
    open: float = Field(default=0.0)
    high: float = Field(default=0.0)
    low: float = Field(default=0.0)
    volume: float = Field(default=0.0)
    ts: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    source: str = Field(default="finnhub", sa_column=Column(String(32)))


class NewsItem(SQLModel, table=True):
    __tablename__ = "news_items"

    id: str = Field(sa_column=Column(String(40), primary_key=True))
    headline: str = Field(sa_column=Column(Text, nullable=False))
    summary: str = Field(default="", sa_column=Column(Text))
    url: str = Field(default="", sa_column=Column(String(1024)))
    image_url: str = Field(default="", sa_column=Column(String(1024)))
    source: str = Field(default="", sa_column=Column(String(160)))
    published_at: datetime = Field(sa_column=Column(DateTime, index=True))
    available_at: datetime | None = Field(default=None, sa_column=Column(DateTime, index=True))
    sentiment: float | None = Field(default=None, index=True)
    sentiment_label: str = Field(default="neutral", sa_column=Column(String(16)))
    sentiment_pos: float = Field(default=0.0)
    sentiment_neg: float = Field(default=0.0)
    sentiment_neu: float = Field(default=0.0)
    novelty: float = Field(default=0.5)
    event_type: str = Field(default="general", sa_column=Column(String(32)))
    importance: float = Field(default=0.5)
    embedding_json: list | None = Field(default=None, sa_column=Column(JSON))
    raw_json: dict | None = Field(default=None, sa_column=Column(JSON))
    fetched_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class NewsSymbolMap(SQLModel, table=True):
    __tablename__ = "news_symbol_map"

    news_id: str = Field(sa_column=Column(String(40), primary_key=True))
    symbol: str = Field(sa_column=Column(String(24), primary_key=True, index=True))


class NewsRead(SQLModel, table=True):
    __tablename__ = "news_reads"

    user_id: int = Field(foreign_key="users.id", primary_key=True)
    news_id: str = Field(sa_column=Column(String(40), primary_key=True))
    read_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class TickerSignalDaily(SQLModel, table=True):
    __tablename__ = "ticker_signal_daily"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    date: str = Field(sa_column=Column(String(10), primary_key=True))
    sentiment_mean: float = Field(default=0.0)
    sentiment_ema_3: float = Field(default=0.0)
    sentiment_ema_7: float = Field(default=0.0)
    sentiment_dispersion: float = Field(default=0.0)
    news_count: int = Field(default=0)
    news_volume_z: float = Field(default=0.0)
    novelty: float = Field(default=0.0)
    news_pulse: float = Field(default=0.0)
    event_flags_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class TickerEmbeddingAnchor(SQLModel, table=True):
    """Daily mean embedding for a ticker — used to weight multi-ticker article sentiment."""

    __tablename__ = "ticker_embedding_anchors"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    date: str = Field(sa_column=Column(String(10), primary_key=True))
    anchor_json: list = Field(default_factory=list, sa_column=Column(JSON))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class AlertRule(SQLModel, table=True):
    __tablename__ = "alert_rules"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    symbol: str = Field(default="", sa_column=Column(String(24)))
    keywords: str = Field(default="", sa_column=Column(String(500)))
    min_severity: str = Field(default="low", sa_column=Column(String(16)))
    enabled: bool = Field(default=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class Alert(SQLModel, table=True):
    __tablename__ = "alerts"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    news_id: str | None = Field(default=None, sa_column=Column(String(40), index=True))
    symbol: str = Field(default="", sa_column=Column(String(24), index=True))
    severity: str = Field(default="low", sa_column=Column(String(16)))
    kind: str = Field(default="news", sa_column=Column(String(32)))
    message: str = Field(default="", sa_column=Column(Text))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime, index=True))
    read_at: datetime | None = Field(default=None, sa_column=Column(DateTime))


class EarningsEvent(SQLModel, table=True):
    __tablename__ = "earnings_events"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    date: str = Field(sa_column=Column(String(10), primary_key=True))
    eps_estimate: float | None = Field(default=None)
    eps_actual: float | None = Field(default=None)
    revenue_estimate: float | None = Field(default=None)


class TrainingJob(SQLModel, table=True):
    __tablename__ = "training_jobs"

    id: str = Field(default_factory=_uuid, sa_column=Column(String(40), primary_key=True))
    kind: str = Field(default="train", sa_column=Column(String(32)))
    preset: str = Field(default="standard", sa_column=Column(String(32)))
    params_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    status: str = Field(default="queued", sa_column=Column(String(24), index=True))
    progress: float = Field(default=0.0)
    message: str = Field(default="", sa_column=Column(Text))
    device: str = Field(default="", sa_column=Column(String(32)))
    log_path: str = Field(default="", sa_column=Column(String(512)))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime, index=True))
    started_at: datetime | None = Field(default=None, sa_column=Column(DateTime))
    finished_at: datetime | None = Field(default=None, sa_column=Column(DateTime))


class ModelRun(SQLModel, table=True):
    __tablename__ = "model_runs"

    id: str = Field(default_factory=_uuid, sa_column=Column(String(40), primary_key=True))
    arch: str = Field(sa_column=Column(String(48), index=True))
    version: str = Field(default="", sa_column=Column(String(64)))
    universe: str = Field(default="", sa_column=Column(String(64)))
    horizon: int = Field(default=5)
    status: str = Field(default="trained", sa_column=Column(String(24)))
    device: str = Field(default="", sa_column=Column(String(32)))
    metrics_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    artifact_path: str = Field(default="", sa_column=Column(String(1024)))
    fingerprint: str = Field(default="", sa_column=Column(String(64)))
    started_at: datetime | None = Field(default=None, sa_column=Column(DateTime))
    finished_at: datetime | None = Field(default=None, sa_column=Column(DateTime))


class PredictionCache(SQLModel, table=True):
    __tablename__ = "prediction_cache"
    __table_args__ = (UniqueConstraint("symbol", "horizon", name="uq_prediction_symbol_horizon"),)

    id: int | None = Field(default=None, primary_key=True)
    symbol: str = Field(sa_column=Column(String(24), index=True))
    horizon: int = Field(default=5)
    model_version: str = Field(default="", sa_column=Column(String(64)))
    fingerprint: str = Field(default="", sa_column=Column(String(64)))
    payload_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    expires_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class Insight(SQLModel, table=True):
    __tablename__ = "insights"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    as_of: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    payload_json: dict = Field(default_factory=dict, sa_column=Column(JSON))


class JobRun(SQLModel, table=True):
    __tablename__ = "job_runs"

    id: int | None = Field(default=None, primary_key=True)
    job: str = Field(sa_column=Column(String(64), index=True))
    status: str = Field(default="ok", sa_column=Column(String(24)))
    detail: str = Field(default="", sa_column=Column(Text))
    started_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    finished_at: datetime | None = Field(default=None, sa_column=Column(DateTime))


class TickerSyncStatus(SQLModel, table=True):
    __tablename__ = "ticker_sync_status"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    status: str = Field(default="pending", sa_column=Column(String(24), index=True))
    stage: str = Field(default="queued", sa_column=Column(String(48)))
    progress: float = Field(default=0.0)
    message: str = Field(default="", sa_column=Column(Text))
    started_at: datetime | None = Field(default=None, sa_column=Column(DateTime))
    finished_at: datetime | None = Field(default=None, sa_column=Column(DateTime))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class PortfolioPosition(SQLModel, table=True):
    __tablename__ = "portfolio_positions"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    symbol: str = Field(sa_column=Column(String(24), nullable=False))
    portfolio_id: int | None = Field(default=None, index=True)
    shares: float = Field(default=0.0)
    cost_basis: float = Field(default=0.0)   # per share
    opened_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    notes: str = Field(default="", sa_column=Column(String(500)))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class Portfolio(SQLModel, table=True):
    __tablename__ = "portfolios"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    name: str = Field(default="Main", sa_column=Column(String(80), nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class MacroObservation(SQLModel, table=True):
    __tablename__ = "macro_observations"

    series_id: str = Field(sa_column=Column(String(32), primary_key=True))
    date: str = Field(sa_column=Column(String(10), primary_key=True))
    value: float | None = Field(default=None)
    fetched_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class SavedScreen(SQLModel, table=True):
    __tablename__ = "saved_screens"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    name: str = Field(sa_column=Column(String(80), nullable=False))
    filters_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class EstimateSnapshot(SQLModel, table=True):
    __tablename__ = "estimate_snapshots"

    symbol: str = Field(sa_column=Column(String(24), primary_key=True))
    date: str = Field(sa_column=Column(String(10), primary_key=True))
    payload_json: dict = Field(default_factory=dict, sa_column=Column(JSON))


class Workspace(SQLModel, table=True):
    __tablename__ = "workspaces"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    name: str = Field(sa_column=Column(String(80), nullable=False))
    layout_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class PredictionLog(SQLModel, table=True):
    """One live ensemble forecast per symbol/horizon/day, later joined with the realized return."""

    __tablename__ = "prediction_log"
    __table_args__ = (
        UniqueConstraint("symbol", "horizon", "as_of", name="uq_prediction_log_symbol_horizon_day"),
        Index("ix_prediction_log_horizon_asof", "horizon", "as_of"),
    )

    id: int | None = Field(default=None, primary_key=True)
    symbol: str = Field(sa_column=Column(String(24), nullable=False, index=True))
    horizon: int = Field(default=5)
    as_of: str = Field(sa_column=Column(String(10), nullable=False))  # YYYY-MM-DD
    model_version: str = Field(default="", sa_column=Column(String(64)))
    expected_return: float = Field(default=0.0)
    q10: float | None = Field(default=None)
    q90: float | None = Field(default=None)
    close_at_pred: float | None = Field(default=None)
    realized_return: float | None = Field(default=None)
    realized_at: datetime | None = Field(default=None, sa_column=Column(DateTime))
    drivers_json: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime))


class SimulationRun(SQLModel, table=True):
    """Persistent RL simulation run — created immediately, result_json filled on completion."""

    __tablename__ = "simulation_runs"
    __table_args__ = (Index("ix_simulation_runs_user_created", "user_id", "created_at"),)

    id: str = Field(default_factory=_uuid, sa_column=Column(String(40), primary_key=True))
    user_id: int = Field(foreign_key="users.id", index=True)
    status: str = Field(default="queued", sa_column=Column(String(24), index=True))
    config_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    result_json: dict | None = Field(default=None, sa_column=Column(JSON))
    partial_json: dict | None = Field(default=None, sa_column=Column(JSON))
    error: str | None = Field(default=None, sa_column=Column(Text))
    progress_pct: float = Field(default=0.0)
    group_id: str | None = Field(default=None, sa_column=Column(String(40), index=True))
    profile_label: str | None = Field(default=None, sa_column=Column(String(32)))
    generation: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime, index=True))
    completed_at: datetime | None = Field(default=None, sa_column=Column(DateTime))
