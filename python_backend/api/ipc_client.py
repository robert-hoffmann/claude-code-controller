"""Async IPC client used by the API service to communicate with worker."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

# ============================================================================
# Project-Specific
# ============================================================================
from python_backend.common.ipc_protocol import (
    IpcProtocolError,
    decode_message,
    encode_message,
    new_request_id,
)

LOGGER = logging.getLogger("ccc.api.ipc")


class WorkerUnavailableError(RuntimeError):
    """Raised when worker IPC is not connected or becomes unavailable."""


class IpcClient:
    """Manage IPC connection, command RPC, and event subscriptions.

    Args:
        socket_path: Worker Unix socket path.
        on_event: Async callback for worker event messages.
        reconnect_delay: Delay between reconnect attempts in seconds.
        on_connected: Optional callback fired after successful connection.
    """

    def __init__(
        self,
        socket_path: Path,
        on_event: Callable[[str, dict[str, Any]], Awaitable[None]],
        reconnect_delay: float = 1.0,
        on_connected: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.socket_path = socket_path
        self.reconnect_delay = reconnect_delay
        self.on_event = on_event
        self.on_connected = on_connected

        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._write_lock = asyncio.Lock()
        self._connected = asyncio.Event()

    @property
    def connected(self) -> bool:
        """Return connection state as a boolean flag."""

        return self._connected.is_set()

    # ============================================================================
    # Lifecycle
    # ============================================================================
    async def start(self) -> None:
        """Start background connection loop when not already running."""

        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run(), name="ipc-client")

    async def stop(self) -> None:
        """Stop background loop and fail pending RPC futures."""

        self._running = False
        self._connected.clear()

        if self._writer:
            self._writer.close()
            await self._writer.wait_closed()
            self._writer = None

        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        self._fail_pending("IPC client stopped")

    # ============================================================================
    # RPC
    # ============================================================================
    async def send_command(
        self,
        cmd: str,
        payload: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Send an RPC command and await worker response.

        Args:
            cmd: Worker command identifier.
            payload: Command payload object.
            timeout: Response timeout in seconds.

        Returns:
            dict[str, Any]: Worker response payload.

        Raises:
            WorkerUnavailableError: If connection is unavailable or write fails.
            RuntimeError: Worker-returned command error.
            TimeoutError: If response future times out.
        """

        if not self.connected or not self._writer:
            raise WorkerUnavailableError("Worker is not connected")

        request_id = new_request_id()
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future

        message = {
            "id": request_id,
            "cmd": cmd,
            "payload": payload or {},
        }

        try:
            async with self._write_lock:
                self._writer.write(encode_message(message))
                await self._writer.drain()
        except Exception as err:
            self._pending.pop(request_id, None)
            raise WorkerUnavailableError(f"Failed to write to worker: {err}") from err

        try:
            result = await asyncio.wait_for(future, timeout=timeout)
            return result
        finally:
            self._pending.pop(request_id, None)

    # ============================================================================
    # Connection Loop
    # ============================================================================
    async def _run(self) -> None:
        """Run reconnect loop and continuously consume worker messages."""

        while self._running:
            try:
                reader, writer = await asyncio.open_unix_connection(str(self.socket_path))
                self._reader = reader
                self._writer = writer
                self._connected.set()
                LOGGER.info("Connected to worker at %s", self.socket_path)

                if self.on_connected:
                    try:
                        await self.on_connected()
                    except Exception:
                        LOGGER.exception("on_connected hook failed")

                await self._read_loop()
            except FileNotFoundError:
                LOGGER.warning("Worker socket not found at %s", self.socket_path)
            except ConnectionRefusedError:
                LOGGER.warning("Worker refused IPC connection")
            except asyncio.CancelledError:
                break
            except Exception:
                LOGGER.exception("IPC connection loop error")
            finally:
                await self._cleanup_connection()

            if self._running:
                await asyncio.sleep(self.reconnect_delay)

    async def _read_loop(self) -> None:
        """Read IPC lines and dispatch to event or pending response handlers.

        Raises:
            WorkerUnavailableError: When the worker disconnects.
        """

        if not self._reader:
            return

        while self._running:
            line = await self._reader.readline()
            if not line:
                raise WorkerUnavailableError("Worker disconnected")

            try:
                data = decode_message(line)
            except IpcProtocolError as err:
                LOGGER.warning("Dropping malformed IPC message: %s", err)
                continue

            if "event" in data:
                event = data.get("event")
                payload = data.get("payload") or {}
                if isinstance(event, str) and isinstance(payload, dict):
                    await self.on_event(event, payload)
                continue

            req_id = data.get("id")
            if not req_id:
                continue
            future = self._pending.get(req_id)
            if not future or future.done():
                continue

            if data.get("ok") is True:
                future.set_result(data.get("result") or {})
            else:
                future.set_exception(RuntimeError(data.get("error") or "Unknown worker error"))

    async def _cleanup_connection(self) -> None:
        """Reset connection state and fail pending requests."""

        self._connected.clear()
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._reader = None
        self._writer = None
        self._fail_pending("Worker disconnected")

    def _fail_pending(self, message: str) -> None:
        """Fail all pending futures with a worker-unavailable error.

        Args:
            message: Error message attached to raised exceptions.
        """

        for future in self._pending.values():
            if not future.done():
                future.set_exception(WorkerUnavailableError(message))
        self._pending.clear()
