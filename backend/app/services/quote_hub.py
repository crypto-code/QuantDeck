from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from typing import Any

import websockets
from fastapi import WebSocket
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import settings
from app.db import SessionLocal
from app.models import QuoteCache
from app.services import finnhub, market_clock
from app.services.symbols import canonical
from app.utils import utcnow

log = logging.getLogger(__name__)


class QuoteHub:
    def __init__(self) -> None:
        self.quotes: dict[str, dict[str, Any]] = {}
        self.clients: dict[WebSocket, set[str]] = {}
        self.refcounts: Counter[str] = Counter()
        self.stream_symbols: set[str] = set()
        self._ws = None
        self._send_lock = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []
        self._seed_tasks: dict[str, asyncio.Task] = {}
        self._started = False
        self._connected = False
        self._persist_at: dict[str, float] = {}
        self._last_full_poll = 0.0
        self._poll_cursor = 0
        self._conviction: dict[str, float] = {}

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._tasks = [
            asyncio.create_task(self._stream_supervisor(), name="alpaca-stream"),
            asyncio.create_task(self._poll_supervisor(), name="quote-poller"),
        ]

    async def stop(self) -> None:
        self._started = False
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    # ------------------------------------------------------------------ clients
    async def register(self, ws: WebSocket, symbols: list[str]) -> None:
        cleaned = {canonical(s) for s in symbols if s}
        self.clients[ws] = cleaned
        for symbol in cleaned:
            self.refcounts[symbol] += 1
            if symbol in self.quotes:
                await self._safe_send(ws, {"type": "quote", "data": self.quotes[symbol]})
        await self._rebalance()
        await self._seed_quotes(cleaned)

    async def unregister(self, ws: WebSocket) -> None:
        symbols = self.clients.pop(ws, set())
        for symbol in symbols:
            self.refcounts[symbol] = max(0, self.refcounts[symbol] - 1)
            if self.refcounts[symbol] == 0:
                self.refcounts.pop(symbol, None)
        await self._rebalance()

    def desired_symbols(self) -> set[str]:
        return set(self.refcounts)

    def _desired_stream(self) -> set[str]:
        ranked = sorted(self.refcounts.items(), key=lambda kv: (-kv[1], kv[0]))
        return {symbol for symbol, _ in ranked[: settings.max_ws_symbols]}

    async def _rebalance(self) -> None:
        desired = self._desired_stream()
        if desired == self.stream_symbols or self._ws is None:
            return
        to_add = sorted(desired - self.stream_symbols)
        to_remove = sorted(self.stream_symbols - desired)
        if to_add:
            await self._send(
                {"action": "subscribe", "trades": to_add, "quotes": to_add}
            )
        if to_remove:
            await self._send(
                {"action": "unsubscribe", "trades": to_remove, "quotes": to_remove}
            )
        self.stream_symbols = desired

    async def _send(self, payload: dict[str, Any]) -> None:
        ws = self._ws
        if ws is None:
            return
        async with self._send_lock:
            try:
                await ws.send(json.dumps(payload))
            except Exception as exc:  # pragma: no cover
                log.debug("Stream send failed: %s", exc)

    async def _safe_send(self, ws: WebSocket, payload: dict[str, Any]) -> None:
        try:
            await ws.send_json(payload)
        except Exception:
            await self.unregister(ws)

    async def broadcast(self, symbol: str) -> None:
        quote = self.quotes.get(symbol)
        if not quote:
            return
        dead: list[WebSocket] = []
        for ws, symbols in list(self.clients.items()):
            if symbol in symbols:
                try:
                    await ws.send_json({"type": "quote", "data": quote})
                except Exception:
                    dead.append(ws)
        for ws in dead:
            await self.unregister(ws)

    async def broadcast_all(self, quotes: list[dict[str, Any]]) -> None:
        if not quotes:
            return
        by_symbol = {q["symbol"]: q for q in quotes}
        dead: list[WebSocket] = []
        for ws, symbols in list(self.clients.items()):
            payload = [by_symbol[s] for s in symbols if s in by_symbol]
            if not payload:
                continue
            try:
                await ws.send_json({"type": "quotes", "data": payload})
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.unregister(ws)

    # ------------------------------------------------------------------- stream
    async def _stream_supervisor(self) -> None:
        if not (settings.alpaca_api_key_id and settings.alpaca_api_secret_key):
            return
        backoff = 3
        while self._started:
            try:
                await self._run_stream()
                backoff = 3
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover
                self._connected = False
                self.stream_symbols = set()
                self._ws = None
                log.info("Alpaca stream disconnect: %s", exc)
                await asyncio.sleep(backoff)
                backoff = min(30, backoff * 2)

    async def _run_stream(self) -> None:
        url = "wss://stream.data.alpaca.markets/v2/iex"
        async with websockets.connect(
            url, ping_interval=20, ping_timeout=20, max_size=4 * 1024 * 1024
        ) as ws:
            await ws.recv()
            await ws.send(
                json.dumps(
                    {
                        "action": "auth",
                        "key": settings.alpaca_api_key_id,
                        "secret": settings.alpaca_api_secret_key,
                    }
                )
            )
            while True:
                raw = await ws.recv()
                messages = json.loads(raw)
                if any(m.get("T") == "success" and m.get("msg") == "authenticated" for m in messages):
                    break
                if any(m.get("T") == "error" for m in messages):
                    raise RuntimeError(messages)

            self._ws = ws
            self._connected = True
            self.stream_symbols = set()
            self._rebalance_now()
            await self._sync_subscription(force=True)

            while True:
                raw = await ws.recv()
                for message in json.loads(raw):
                    await self._handle_stream_message(message)

    def _rebalance_now(self) -> None:
        self.stream_symbols = self._desired_stream()

    async def _sync_subscription(self, force: bool = False) -> None:
        desired = self._desired_stream()
        current = set() if force else self.stream_symbols
        to_add = sorted(desired - current)
        to_remove = sorted(current - desired)
        if to_add:
            await self._send({"action": "subscribe", "trades": to_add, "quotes": to_add})
        if to_remove:
            await self._send({"action": "unsubscribe", "trades": to_remove, "quotes": to_remove})
        self.stream_symbols = desired

    async def _handle_stream_message(self, message: dict[str, Any]) -> None:
        kind = message.get("T")
        symbol = canonical(message.get("S", ""))
        if not symbol:
            return
        if kind == "t":
            price = float(message.get("p") or 0)
            if price <= 0:
                return
            await self._apply_price(symbol, price, source="alpaca-iex", volume=message.get("s"))
        elif kind == "q":
            bid = float(message.get("bp") or 0)
            ask = float(message.get("ap") or 0)
            if bid > 0 and ask > 0:
                await self._apply_price(symbol, (bid + ask) / 2, source="alpaca-iex")
        elif kind == "error":
            log.debug("Alpaca stream error: %s", message)

    async def _apply_price(
        self, symbol: str, price: float, source: str, volume: float | None = None
    ) -> None:
        now = time.time()
        quote = self.quotes.get(symbol) or {
            "symbol": symbol,
            "price": 0.0,
            "change": 0.0,
            "change_pct": 0.0,
            "prev_close": 0.0,
            "open": 0.0,
            "high": 0.0,
            "low": 0.0,
            "volume": 0.0,
            "ts": now,
            "source": source,
        }
        quote["price"] = round(price, 4)
        prev_close = quote.get("prev_close") or 0.0
        if prev_close:
            quote["change"] = round(price - prev_close, 4)
            quote["change_pct"] = round((price - prev_close) / prev_close * 100, 4)
        quote["ts"] = now
        quote["source"] = source
        if volume:
            quote["volume"] = float(quote.get("volume") or 0) + float(volume)
        self.quotes[symbol] = quote
        await self.broadcast(symbol)
        await self._maybe_persist(symbol, quote)

    async def _maybe_persist(self, symbol: str, quote: dict[str, Any]) -> None:
        now = time.time()
        if now - self._persist_at.get(symbol, 0) < 60:
            return
        self._persist_at[symbol] = now
        try:
            async with SessionLocal() as session:
                payload = {
                    "symbol": symbol,
                    "price": quote["price"],
                    "change": quote["change"],
                    "change_pct": quote["change_pct"],
                    "prev_close": quote.get("prev_close") or 0,
                    "open": quote.get("open") or 0,
                    "high": quote.get("high") or 0,
                    "low": quote.get("low") or 0,
                    "volume": quote.get("volume") or 0,
                    "ts": utcnow(),
                    "source": quote.get("source") or "alpaca-iex",
                }
                stmt = sqlite_insert(QuoteCache).values(payload)
                stmt = stmt.on_conflict_do_update(
                    index_elements=[QuoteCache.symbol],
                    set_={k: getattr(stmt.excluded, k) for k in payload if k != "symbol"},
                )
                await session.execute(stmt)
                await session.commit()
        except Exception as exc:  # pragma: no cover
            log.debug("Quote persist failed: %s", exc)

    async def _seed_quotes(self, symbols: set[str]) -> None:
        missing = [s for s in symbols if s not in self.quotes]
        for symbol in missing[:30]:
            quote = await finnhub.quote(symbol)
            if quote:
                self.quotes[symbol] = quote
                await self.broadcast(symbol)

    # -------------------------------------------------------------------- polls
    async def _poll_supervisor(self) -> None:
        while self._started:
            try:
                state = await market_clock.get_market_state()
                interval = 15 if state["is_open"] else 60
                if not self._connected:
                    interval = min(interval, 20)
                symbols = self.desired_symbols()
                if symbols:
                    streamed = self.stream_symbols if self._connected else set()
                    candidates = sorted(symbols - streamed)
                    if not candidates:
                        candidates = sorted(symbols)
                    # Finnhub free tier: keep the per-cycle batch under the rate cap.
                    batch = candidates[:15] if state["is_open"] else candidates[:8]
                    if self._connected and not (time.time() - self._last_full_poll > 90):
                        batch = batch[:5]
                    for symbol in batch:
                        quote = await finnhub.quote(symbol)
                        if quote:
                            existing = self.quotes.get(symbol, {})
                            if existing.get("prev_close") and not quote.get("prev_close"):
                                quote["prev_close"] = existing["prev_close"]
                            self.quotes[symbol] = quote
                            await self.broadcast(symbol)
                            await self._maybe_persist(symbol, quote)
                    self._last_full_poll = time.time()
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover
                log.warning("Quote poll failed: %s", exc)
                await asyncio.sleep(15)

    async def get_cached(self, symbol: str) -> dict[str, Any] | None:
        return self.quotes.get(canonical(symbol))


hub = QuoteHub()
