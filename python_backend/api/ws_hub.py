"""WebSocket client hub for broadcasting backend events."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket


class WsHub:
    """Manage active websocket clients and broadcast event payloads."""

    def __init__(self) -> None:
        """Initialize empty client set and synchronization lock."""

        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def add(self, ws: WebSocket) -> None:
        """Accept and register a websocket client.

        Args:
            ws: Websocket connection to add.
        """

        await ws.accept()
        async with self._lock:
            self._clients.add(ws)

    async def remove(self, ws: WebSocket) -> None:
        """Remove a websocket client from registry.

        Args:
            ws: Websocket connection to remove.
        """

        async with self._lock:
            self._clients.discard(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        """Send payload to all connected clients and evict stale sockets.

        Args:
            payload: JSON-serializable event payload.
        """

        data = json.dumps(payload)
        stale: list[WebSocket] = []
        async with self._lock:
            clients = list(self._clients)
        for ws in clients:
            try:
                await ws.send_text(data)
            except Exception:
                stale.append(ws)

        if stale:
            async with self._lock:
                for ws in stale:
                    self._clients.discard(ws)

    async def send_to(self, ws: WebSocket, payload: dict[str, Any]) -> None:
        """Send one payload to a specific websocket client.

        Args:
            ws: Target websocket.
            payload: JSON-serializable payload.
        """

        await ws.send_text(json.dumps(payload))
