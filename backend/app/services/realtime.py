from __future__ import annotations

from typing import Any

from fastapi import WebSocket


class AlertHub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, int] = {}

    async def register(self, ws: WebSocket, user_id: int) -> None:
        self.clients[ws] = user_id

    async def unregister(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)

    async def broadcast(self, user_id: int | None, payload: dict[str, Any]) -> None:
        dead = []
        for ws, client_user in list(self.clients.items()):
            if user_id is not None and client_user != user_id:
                continue
            try:
                await ws.send_json({"type": "alert", "data": payload})
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.pop(ws, None)


alert_hub = AlertHub()
