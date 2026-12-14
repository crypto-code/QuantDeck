"""Extractive summaries of SEC documents (TF-IDF centrality + position). Only sec.gov hosts allowed."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import settings

log = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
CACHE_TTL = 24 * 3600
MAX_REDIRECTS = 5
MAX_SENTENCES = 30
STORED_CANDIDATES = 60

HEADERS = {
    "User-Agent": settings.sec_user_agent,
    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
}

BOILERPLATE_PATTERNS = [
    r"forward[- ]looking statements?",
    r"private securities litigation reform act",
    r"safe harbor",
    r"table of contents",
    r"^\s*index\s*$",
    r"undue reliance",
    r"incorporated (herein )?by reference",
    r"pursuant to the requirements of the securities exchange act",
    r"indicate by check mark",
    r"securities registered pursuant to section",
    r"commission file number",
    r"\(exact name of registrant",
    r"i\.r\.s\. employer",
    r"/s/",
    r"exhibit \d",
    r"xbrl",
    r"inline xbrl",
    r"https?://",
]
_BOILER_RE = re.compile("|".join(BOILERPLATE_PATTERNS), re.IGNORECASE)
_PAGE_RE = re.compile(r"^\s*(page\s*)?[--]?\s*\d{1,3}\s*[--]?\s*$|^\s*[ivxlc]{1,6}\s*$", re.IGNORECASE)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[\"'(\[]?[A-Z0-9])")
_ABBREV_RE = re.compile(r"\b(Inc|Corp|Co|Ltd|No|Nos|U\.S|Mr|Ms|Dr|vs|etc|approx|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.", re.IGNORECASE)


# ---------------------------------------------------------------- URL guard

def validate_url(url: str) -> str:
    """Return the URL if it's https on sec.gov (or a subdomain); raise ValueError otherwise."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url is required")
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme.lower() != "https":
        raise ValueError("only https URLs are allowed")
    if parts.username or parts.password:
        raise ValueError("credentials in URL are not allowed")
    host = (parts.hostname or "").lower().rstrip(".")
    if not (host == "sec.gov" or host.endswith(".sec.gov")):
        raise ValueError("only sec.gov URLs are allowed")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("invalid port") from exc
    if port not in (None, 443):
        raise ValueError("non-standard ports are not allowed")
    return url


# ---------------------------------------------------------------- text extraction

def html_to_text(html: str) -> str:
    """Strip markup (and inline-XBRL headers/hidden blocks) into newline-separated text."""
    try:
        from bs4 import BeautifulSoup  # noqa: PLC0415
    except ImportError:  # pragma: no cover - bs4 is installed in this project
        BeautifulSoup = None  # type: ignore[assignment]

    if BeautifulSoup is not None:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "head", "title", "noscript", "ix:header", "xbrli:context"]):
            tag.decompose()
        for tag in soup.find_all(style=re.compile(r"display\s*:\s*none", re.IGNORECASE)):
            tag.decompose()
        for table in soup.find_all("table"):
            # Financial tables produce fragmentary "sentences"; keep only prose-like cells.
            table.decompose()
        text = soup.get_text("\n")
    else:
        text = re.sub(r"(?is)<(script|style|head|ix:header)[^>]*>.*?</\1>", " ", html)
        text = re.sub(r"(?is)<table.*?</table>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        import html as html_mod  # noqa: PLC0415

        text = html_mod.unescape(text)
    text = text.replace("\xa0", " ")
    return text


def clean_lines(text: str) -> list[str]:
    """Drop boilerplate: short lines, page numbers, TOC rows, disclaimers."""
    out: list[str] = []
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or _PAGE_RE.match(line):
            continue
        if re.search(r"\.{4,}|...{2,}", line):  # TOC dot leaders
            continue
        if line.count("|") >= 2:  # running page headers/footers ("Acme | 2025 Form 10-K | 8")
            continue
        out.append(line)
    # Merge wrapped lines into paragraphs; keep only lines long enough to carry prose.
    paragraphs: list[str] = []
    buf: list[str] = []
    for line in out:
        buf.append(line)
        if re.search(r"[.!?:][\"')\]]?$", line):
            paragraphs.append(" ".join(buf))
            buf = []
    if buf:
        paragraphs.append(" ".join(buf))
    return [p for p in paragraphs if len(p.split()) >= 8]


def split_sentences(text: str) -> list[str]:
    protected = _ABBREV_RE.sub(lambda m: m.group(0).replace(".", "<DOT>"), text)
    parts = _SENT_SPLIT_RE.split(protected)
    sentences = []
    for part in parts:
        s = re.sub(r"\s+", " ", part.replace("<DOT>", ".")).strip()
        if s:
            sentences.append(s)
    return sentences


def _is_good_sentence(sentence: str) -> bool:
    words = sentence.split()
    if not 8 <= len(words) <= 90:
        return False
    if _BOILER_RE.search(sentence):
        return False
    letters = sum(c.isalpha() for c in sentence)
    if letters < 0.6 * len(sentence):  # numeric/tabular residue
        return False
    if sum(1 for w in words if w.isupper() and len(w) > 2) > 0.5 * len(words):  # ALL-CAPS headings
        return False
    return True


def rank_sentences(text: str) -> tuple[list[tuple[int, float, str]], int]:
    """Return ([(position, score, sentence)] sorted by score desc, word_count)."""
    paragraphs = clean_lines(text)
    word_count = sum(len(p.split()) for p in paragraphs)
    sentences: list[str] = []
    seen: set[str] = set()
    for para in paragraphs:
        for s in split_sentences(para):
            key = re.sub(r"\W+", "", s.lower())[:200]
            if key in seen or not _is_good_sentence(s):
                continue
            seen.add(key)
            sentences.append(s)
    if not sentences:
        return [], word_count
    if len(sentences) == 1:
        return [(0, 1.0, sentences[0])], word_count

    import numpy as np  # noqa: PLC0415
    from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: PLC0415

    try:
        matrix = TfidfVectorizer(stop_words="english", sublinear_tf=True, min_df=1).fit_transform(sentences)
    except ValueError:  # only stop words
        return [(i, 0.0, s) for i, s in enumerate(sentences)], word_count
    sim = (matrix @ matrix.T).toarray()
    np.fill_diagonal(sim, 0.0)
    centrality = sim.sum(axis=1)
    if centrality.max() > 0:
        centrality = centrality / centrality.max()
    n = len(sentences)
    position = 1.0 - np.arange(n) / n  # earlier sentences slightly favoured
    lengths = np.array([len(s.split()) for s in sentences], dtype=float)
    length_pen = np.clip(lengths / 15.0, 0.4, 1.0)
    scores = (0.75 * centrality + 0.25 * position) * length_pen
    # Maximal marginal relevance: order candidates so near-duplicate boilerplate isn't picked twice.
    relevance = scores / scores.max() if scores.max() > 0 else scores
    remaining = list(np.argsort(-relevance)[: max(STORED_CANDIDATES * 3, 1)])
    chosen: list[int] = []
    while remaining and len(chosen) < STORED_CANDIDATES:
        if chosen:
            redundancy = sim[np.ix_(remaining, chosen)].max(axis=1)
            mmr = 0.65 * relevance[remaining] - 0.35 * redundancy
            pick = remaining[int(np.argmax(mmr))]
        else:
            pick = remaining[0]
        chosen.append(int(pick))
        remaining.remove(pick)
    ranked = [(i, float(scores[i]), sentences[i]) for i in chosen]
    return ranked, word_count


def _select(ranked: list[tuple[int, float, str]], n: int) -> list[str]:
    top = sorted(ranked[: max(1, n)], key=lambda t: t[0])
    return [s for _, _, s in top]


def summarize_text(text: str, n: int = 8) -> list[str]:
    """Pure extractive summary of plain text (or HTML) - top-n sentences in original order."""
    if "<" in text and re.search(r"<\s*(html|body|div|p|span|br|table)\b", text, re.IGNORECASE):
        text = html_to_text(text)
    ranked, _ = rank_sentences(text)
    return _select(ranked, n)


# ---------------------------------------------------------------- fetch + cache

def _cache_path(url: str) -> Path:
    base = Path(settings.cache_dir or settings.data_dir / "cache") / "summaries"
    return base / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.json"


def _read_cache(url: str) -> dict[str, Any] | None:
    path = _cache_path(url)
    try:
        if not path.exists() or time.time() - path.stat().st_mtime > CACHE_TTL:
            return None
        data = json.loads(path.read_text("utf-8"))
        return data if data.get("url") == url else None
    except (OSError, ValueError):
        return None


def _write_cache(url: str, data: dict[str, Any]) -> None:
    path = _cache_path(url)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), "utf-8")
        tmp.replace(path)
    except OSError as exc:  # pragma: no cover
        log.debug("summary cache write failed: %s", exc)


async def _fetch_document(url: str) -> str:
    """GET with manual redirect handling (each hop re-validated) and a 5 MB cap."""
    current = validate_url(url)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0), headers=HEADERS, follow_redirects=False
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            async with client.stream("GET", current) as response:
                if response.is_redirect:
                    location = response.headers.get("location") or ""
                    current = validate_url(urljoin(current, location))
                    continue
                response.raise_for_status()
                length = response.headers.get("content-length")
                if length and length.isdigit() and int(length) > MAX_BYTES:
                    raise ValueError("document exceeds 5 MB limit")
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError("document exceeds 5 MB limit")
                    chunks.append(chunk)
                body = b"".join(chunks)
                encoding = response.encoding or "utf-8"
                try:
                    return body.decode(encoding, errors="replace")
                except LookupError:
                    return body.decode("utf-8", errors="replace")
        raise ValueError("too many redirects")


async def summarize_url(url: str, sentences: int = 8) -> dict[str, Any]:
    url = validate_url(url)
    n = max(1, min(int(sentences or 8), MAX_SENTENCES))
    cached = _read_cache(url)
    if cached is not None:
        ranked = [tuple(item) for item in cached.get("ranked") or []]
        return {"url": url, "sentences": _select(ranked, n), "word_count": cached.get("word_count", 0), "cached": True}

    document = await _fetch_document(url)

    def _work() -> tuple[list[tuple[int, float, str]], int]:
        looks_html = bool(re.search(r"<\s*(html|body|div|p|span|br|table|document)\b", document[:20000], re.I))
        text = html_to_text(document) if looks_html else document
        return rank_sentences(text)

    ranked, word_count = await asyncio.to_thread(_work)
    _write_cache(url, {"url": url, "word_count": word_count, "ranked": [list(r) for r in ranked[:STORED_CANDIDATES]],
                       "fetched_at": time.time()})
    return {"url": url, "sentences": _select(ranked, n), "word_count": word_count, "cached": False}
