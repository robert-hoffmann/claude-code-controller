"""FastAPI service that bridges HTTP/WebSocket clients to worker IPC."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
import logging
from dataclasses import dataclass
from typing import Any

# ============================================================================
# Third-Party Packages
# ============================================================================
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

# ============================================================================
# Project-Specific
# ============================================================================
from python_backend.common.settings import settings

from .ipc_client import IpcClient
from .routes import create_api_router
from .state_mirror import StateMirror
from .ws_hub import WsHub

LOGGER = logging.getLogger("ccc.api")


@dataclass(slots=True)
class BackendService:
    """Container for runtime dependencies attached to FastAPI app state.

    Attributes:
        ipc: Worker IPC client.
        mirror: In-memory state mirror synchronized from worker events.
        ws_hub: WebSocket connection hub.
        sync_task: Background snapshot sync task.
    """

    ipc: IpcClient
    mirror: StateMirror
    ws_hub: WsHub
    sync_task: asyncio.Task[None] | None = None


app = FastAPI(title="claude-code-controller-python", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(create_api_router())


@app.on_event("startup")
async def startup() -> None:
    """Initialize IPC client, state mirror, and snapshot synchronization task."""

    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    mirror = StateMirror()
    ws_hub = WsHub()

    async def handle_worker_event(event: str, payload: dict[str, Any]) -> None:
        ws_events = mirror.handle_worker_event(event, payload)
        for ws_event in ws_events:
            await ws_hub.broadcast(ws_event)

    ipc = IpcClient(
        settings.socket_path,
        on_event=handle_worker_event,
        reconnect_delay=settings.reconnect_delay_seconds,
    )

    service = BackendService(ipc=ipc, mirror=mirror, ws_hub=ws_hub)
    app.state.backend_service = service

    await ipc.start()
    service.sync_task = asyncio.create_task(_snapshot_sync_loop(service), name="snapshot-sync")


@app.on_event("shutdown")
async def shutdown() -> None:
    """Stop background tasks and close IPC connection."""

    service: BackendService = app.state.backend_service
    if service.sync_task:
        service.sync_task.cancel()
        try:
            await service.sync_task
        except asyncio.CancelledError:
            pass
    await service.ipc.stop()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    """Attach websocket client to event hub and stream mirrored snapshots/events.

    Args:
        ws: Active FastAPI websocket connection.
    """

    service: BackendService = app.state.backend_service
    await service.ws_hub.add(ws)
    try:
        await service.ws_hub.send_to(ws, service.mirror.ws_snapshot())
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await service.ws_hub.remove(ws)


async def _snapshot_sync_loop(service: BackendService) -> None:
    """Synchronize state mirror from worker snapshot after reconnects.

    Args:
        service: Backend service container.
    """

    synced = False
    while True:
        try:
            if service.ipc.connected and not synced:
                snapshot = await service.ipc.send_command("state.snapshot", {}, timeout=5.0)
                service.mirror.apply_snapshot(snapshot)
                synced = True
            elif not service.ipc.connected:
                synced = False
        except Exception as err:
            LOGGER.warning("Snapshot sync failed: %s", err)
            synced = False

        await asyncio.sleep(1.0)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "python_backend.api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
        log_level=settings.log_level.lower(),
    )
