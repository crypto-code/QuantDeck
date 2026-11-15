from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx

from app.config import settings
from app.services.market_clock import news_available_at
from app.services.symbols import canonical
from app.utils import safe_float

log = logging.getLogger(__name__)

DAILY_URL = "https://data.gdeltproject.org/events/{day}.export.CSV.zip"
GDELT_START = date(2017, 1, 1)
MAX_ITEMS_PER_SYMBOL_DAY = 20

GDELT_ALIASES: dict[str, list[str]] = {
    "AAPL": ["apple", "apple inc", "apple computer"],
    "AMD": ["advanced micro devices", "amd"],
    "AMZN": ["amazon", "amazon.com", "amazon web services", "aws"],
    "AVGO": ["broadcom", "avgo"],
    "COST": ["costco", "costco wholesale"],
    "GOOG": ["google", "alphabet", "alphabet inc", "google llc"],
    "GOOGL": ["google", "alphabet", "alphabet inc", "google llc"],
    "JPM": ["jpmorgan", "jpmorgan chase", "jp morgan"],
    "META": ["meta platforms", "facebook", "instagram", "whatsapp"],
    "MSFT": ["microsoft", "microsoft corp", "microsoft corporation"],
    "NFLX": ["netflix"],
    "NVDA": ["nvidia", "nvidia corp", "nvidia corporation"],
    "TSLA": ["tesla", "tesla motors", "tesla inc"],
}

BUSINESS_TYPES = {"BUS", "MNC"}


def _patterns(symbols: list[str] | None) -> dict[str, re.Pattern[str]]:
    selected = [canonical(symbol) for symbol in (symbols or GDELT_ALIASES)]
    output: dict[str, re.Pattern[str]] = {}
    for symbol in selected:
        aliases = GDELT_ALIASES.get(symbol)
        if not aliases:
            continue
        alternatives = "|".join(re.escape(alias) for alias in aliases)
        output[symbol] = re.compile(rf"\b(?:{alternatives})\b", re.IGNORECASE)
    return output


def _actor_matches(name: str, types: tuple[str, str, str], patterns: dict[str, re.Pattern[str]]) -> set[str]:
    if not name or not any(code in BUSINESS_TYPES for code in types if code):
        return set()
    return {symbol for symbol, regex in patterns.items() if regex.search(name)}


def _headline(url: str, symbols: list[str]) -> str:
    path = unquote(urlparse(url).path)
    slug = path.rstrip("/").rsplit("/", 1)[-1]
    if slug.lower().endswith(".html"):
        slug = slug[:-5]
    words = re.sub(r"[-_]+", " ", slug).strip()
    if words and len(words) >= 8:
        return words[:220]
    return f"{', '.join(sorted(symbols))} · GDELT news event"


def _source(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _sentiment_label(value: float) -> str:
    if value >= 0.15:
        return "positive"
    if value <= -0.15:
        return "negative"
    return "neutral"


def _export_rows(content: bytes):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if not names:
            return
        with archive.open(names[0]) as handle:
            text = handle.read().decode("utf-8", errors="replace")
        for line in text.splitlines():
            row = line.split("\t")
            if len(row) > 57:
                yield row


def parse_export_day(
    content: bytes,
    day: date,
    symbols: list[str] | None = None,
) -> list[dict[str, Any]]:
    patterns = _patterns(symbols)
    if not patterns:
        return []
    records: dict[str, dict[str, Any]] = {}
    for row in _export_rows(content):
        matched: set[str] = set()
        matched |= _actor_matches(row[6], (row[12], row[13], row[14]), patterns)
        matched |= _actor_matches(row[16], (row[22], row[23], row[24]), patterns)
        if not matched:
            continue
        url = (row[57] or "").strip().split("#", 1)[0]
        if not url:
            continue
        record = records.setdefault(
            url,
            {
                "symbols": set(),
                "tones": [],
                "event_codes": set(),
                "actors": set(),
                "articles": 0,
            },
        )
        record["symbols"].update(matched)
        tone = safe_float(row[34])
        if tone is not None:
            record["tones"].append(float(tone))
        record["event_codes"].add(row[26])
        record["actors"].update({row[6], row[16]} - {""})
        record["articles"] = max(record["articles"], int(safe_float(row[33]) or 0))

    items: list[dict[str, Any]] = []
    published = datetime.combine(day, time(21, 0), tzinfo=timezone.utc).replace(tzinfo=None)
    for url, record in records.items():
        symbols_list = sorted(record["symbols"])
        tones = record["tones"]
        tone = sum(tones) / len(tones) if tones else 0.0
        sentiment = max(-1.0, min(1.0, tone / 100.0))
        items.append(
            {
                "id": "gdelt-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:24],
                "headline": _headline(url, symbols_list),
                "summary": f"GDELT event coverage for {', '.join(symbols_list)}.",
                "url": url,
                "image_url": "",
                "source": _source(url) or "GDELT",
                "published_at": published,
                "available_at": news_available_at(published),
                "sentiment": sentiment,
                "sentiment_label": _sentiment_label(sentiment),
                "sentiment_pos": max(sentiment, 0.0),
                "sentiment_neg": max(-sentiment, 0.0),
                "sentiment_neu": max(0.0, 1.0 - abs(sentiment)),
                "novelty": 0.5,
                "event_type": "general",
                "importance": min(1.0, 0.35 + 0.08 * len(record["event_codes"])),
                "raw_json": {
                    "provider": "gdelt",
                    "day": day.isoformat(),
                    "event_codes": sorted(record["event_codes"]),
                    "actors": sorted(record["actors"]),
                    "num_articles": record["articles"],
                    "avg_tone": round(tone, 4),
                },
                "symbols": symbols_list,
            }
        )

    selected: set[str] = set()
    for symbol in patterns:
        candidates = [item for item in items if symbol in item["symbols"]]
        candidates.sort(
            key=lambda item: (
                int((item.get("raw_json") or {}).get("num_articles") or 0),
                abs(float(item.get("sentiment") or 0.0)),
            ),
            reverse=True,
        )
        selected.update(item["url"] for item in candidates[:MAX_ITEMS_PER_SYMBOL_DAY])
    return [item for item in items if item["url"] in selected]


def _state_path() -> Path:
    return settings.cache_dir / "gdelt_backfill.json"


def load_state() -> dict[str, list[str]]:
    path = _state_path()
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text())
        completed = payload.get("completed", {})
        if isinstance(completed, list):
            return {"ALL": completed}
        return {str(key): list(value) for key, value in completed.items()}
    except Exception:
        return {}


def save_state(completed: dict[str, list[str]]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"completed": completed}, indent=2))
    tmp.replace(path)


def iter_days(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


async def fetch_export(day: date, client: httpx.AsyncClient) -> bytes | None:
    if day < GDELT_START:
        return None
    response = await client.get(DAILY_URL.format(day=day.strftime("%Y%m%d")))
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.content


async def fetch_day(
    day: date,
    symbols: list[str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=60.0, follow_redirects=True)
    try:
        content = await fetch_export(day, client)
        return parse_export_day(content, day, symbols) if content else []
    finally:
        if owns_client:
            await client.aclose()
