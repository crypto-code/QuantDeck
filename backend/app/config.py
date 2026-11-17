from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(ROOT_DIR.parent / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AlphaScope"
    environment: str = "development"
    log_level: str = "INFO"
    # Empty → generated once and persisted to <data_dir>/.secret_key so sessions survive restarts.
    secret_key: str = ""
    access_token_minutes: int = 60
    refresh_token_days: int = 30
    # data_dir drives database_url / model_dir / cache_dir unless those are set explicitly.
    data_dir: Path = Field(default=DATA_DIR, validation_alias=AliasChoices("ALPHASCOPE_DATA_DIR", "DATA_DIR"))
    database_url: str = ""
    model_dir: Path | None = None
    cache_dir: Path | None = None
    # Built SPA served by the API (desktop builds point this at the bundled copy).
    static_dir: Path = Field(
        default=ROOT_DIR / "frontend" / "dist",
        validation_alias=AliasChoices("ALPHASCOPE_STATIC_DIR", "STATIC_DIR"),
    )
    api_host: str = Field(default="127.0.0.1", validation_alias=AliasChoices("ALPHASCOPE_API_HOST", "API_HOST"))
    api_port: int = Field(default=8011, validation_alias=AliasChoices("ALPHASCOPE_API_PORT", "API_PORT"))

    finnhub_api_key: str = ""
    alpaca_api_key_id: str = ""
    alpaca_api_secret_key: str = ""
    alpaca_feed: str = "iex"
    # Trading API base (clock/assets). Empty = auto: paper-api for PK… keys, live otherwise.
    alpaca_trading_base: str = ""
    fred_api_key: str = ""  # optional; FRED CSV downloads work without it
    sec_user_agent: str = "AlphaScope/0.1 (local research; contact: alphascope@example.com)"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    ml_worker_port: int = Field(default=8010, validation_alias=AliasChoices("ALPHASCOPE_WORKER_PORT", "ML_WORKER_PORT"))
    ml_worker_url: str = ""  # derived from ml_worker_port when empty
    enable_scheduler: bool = True
    enable_chronos: bool = True
    predict_on_demand: bool = True

    news_poll_minutes_open: int = 5
    news_poll_minutes_closed: int = 30
    news_retention_days: int = 3650
    news_signal_lookback_days: int = 4000
    gdelt_backfill_concurrency: int = 4
    gdelt_backfill_years: int = 10
    recency_half_life_days: int = 252
    default_horizon: int = 5
    prediction_ttl_hours: int = 12
    max_ws_symbols: int = 30
    quote_poll_seconds: int = 15

    sentiment_model: str = "ProsusAI/finbert"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    chronos_model: str = "amazon/chronos-2"
    chronos_fallback_model: str = "amazon/chronos-bolt-small"
    device: str = "auto"

    use_embedding_features: bool = False  # add PCA-reduced news embeddings as ML features (retrain required)

    index_symbols: str = "SPY,QQQ,DIA,IWM"
    market_universe: str = (
        "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AVGO,BRK-B,JPM,LLY,V,UNH,XOM,MA,COST,"
        "HD,PG,JNJ,ABBV,WMT,NFLX,KO,PEP,AMD,CRM,ADBE,CVX,MRK,BAC,ORCL,CSCO,ACN,MCD,"
        "LIN,ABT,TMO,DIS,INTU,QCOM,DHR,TXN,VZ,AMGN,IBM,CAT,NKE,AMAT,GE,BA,SBUX,"
        "GS,BLK,ISRG,MDT,RTX,HON,PLD,SPGI,ELV,PFE,DE,ADP,ADI,LRCX,REGN,"
        "VRTX,CI,CB,ZTS,SO,DUK,BDX,APD,ETN,EMR,FDX,NSC,WM,ECL,SHW,PSA,"
        "AON,MSI,ROP,CSX,AJG,CME,CL,ITW,PH,TT,FTNT,ADSK,MPC,PSX,OXY,SLB,"
        "XLE,XLK,XLF,XLV,XLY,XLP,XLI,XLB,XLU,XLRE,XLC"
    )
    fast_universe: str = (
        "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AMD,NFLX,JPM,AVGO,COST"
    )
    standard_universe: str = ""  # defaults to market_universe
    deep_universe: str = ""  # defaults to market_universe

    @model_validator(mode="after")
    def _derive_paths(self) -> "Settings":
        self.data_dir = Path(self.data_dir).expanduser()
        if not self.database_url:
            self.database_url = f"sqlite+aiosqlite:///{self.data_dir / 'alphascope.db'}"
        if self.model_dir is None:
            self.model_dir = self.data_dir / "models"
        if self.cache_dir is None:
            self.cache_dir = self.data_dir / "cache"
        if not self.ml_worker_url:
            self.ml_worker_url = f"http://127.0.0.1:{self.ml_worker_port}"
        return self

    def _ensure_secret(self) -> None:
        if self.secret_key:
            return
        path = self.data_dir / ".secret_key"
        try:
            existing = path.read_text().strip() if path.exists() else ""
        except OSError:
            existing = ""
        if existing:
            self.secret_key = existing
            return
        self.secret_key = secrets.token_urlsafe(48)
        try:
            path.write_text(self.secret_key)
            path.chmod(0o600)
        except OSError:  # read-only data dir: fall back to a per-process key
            pass

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

    @property
    def index_symbol_list(self) -> list[str]:
        return [x.strip().upper() for x in self.index_symbols.split(",") if x.strip()]

    @property
    def fund_symbols(self) -> frozenset[str]:
        """Index/sector ETFs: no earnings or company fundamentals, so per-company jobs skip them."""
        return frozenset(self.index_symbol_list) | {
            "XLE", "XLK", "XLF", "XLV", "XLY", "XLP", "XLI", "XLB", "XLU", "XLRE", "XLC",
        }

    @property
    def market_universe_list(self) -> list[str]:
        return [x.strip().upper() for x in self.market_universe.split(",") if x.strip()]

    @property
    def fast_universe_list(self) -> list[str]:
        return [x.strip().upper() for x in self.fast_universe.split(",") if x.strip()]

    @property
    def standard_universe_list(self) -> list[str]:
        if self.standard_universe.strip():
            return [x.strip().upper() for x in self.standard_universe.split(",") if x.strip()]
        return self.market_universe_list

    @property
    def deep_universe_list(self) -> list[str]:
        if self.deep_universe.strip():
            return [x.strip().upper() for x in self.deep_universe.split(",") if x.strip()]
        return self.market_universe_list

    @property
    def has_market_keys(self) -> bool:
        return bool(self.finnhub_api_key and self.alpaca_api_key_id and self.alpaca_api_secret_key)

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.model_dir, self.cache_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    settings._ensure_secret()
    return settings


settings = get_settings()
