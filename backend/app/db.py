from __future__ import annotations

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=False,
    future=True,
    connect_args={"timeout": 30},
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA cache_size=-32000")   # 32 MB page cache
    cursor.execute("PRAGMA temp_store=MEMORY")   # temp B-trees in memory
    cursor.execute("PRAGMA mmap_size=268435456") # 256 MB memory-mapped I/O
    cursor.close()


SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


# (table, column, SQL type/default) — appended as models gain columns.
_COLUMN_MIGRATIONS: list[tuple[str, str, str]] = [
    ("news_items", "available_at", "DATETIME"),
    ("portfolio_positions", "portfolio_id", "INTEGER"),
    ("prediction_log", "drivers_json", "JSON"),
    ("simulation_runs", "partial_json", "JSON"),
    ("simulation_runs", "group_id", "TEXT"),
    ("simulation_runs", "profile_label", "TEXT"),
    ("simulation_runs", "generation", "INTEGER"),
]


async def _add_column_if_missing(conn, table: str, column: str, ddl: str) -> None:
    """create_all() never alters existing tables; add new nullable columns in place."""
    result = await conn.execute(text(f"PRAGMA table_info({table})"))
    columns = {row[1] for row in result}
    if columns and column not in columns:
        await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


async def init_db() -> None:
    from app import models  # noqa: F401  (register tables)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
        for table, column, ddl in _COLUMN_MIGRATIONS:
            await _add_column_if_missing(conn, table, column, ddl)
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_news_items_available_at ON news_items (available_at)")
        )
        # Partial index covering only non-GDELT news by recency — the hot query path
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_news_items_human_pub "
                "ON news_items (published_at DESC) "
                "WHERE id NOT LIKE 'gdelt-%'"
            )
        )
        # Covering index for the symbol-map EXISTS subquery
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_news_symbol_map_news_symbol "
                "ON news_symbol_map (news_id, symbol)"
            )
        )


async def get_session() -> AsyncSession:
    async with SessionLocal() as session:
        yield session


def sync_database_path() -> str:
    """Path used by the ML worker's plain sqlite3 connection."""
    url = settings.database_url
    return url.split("///", 1)[1] if "///" in url else url
