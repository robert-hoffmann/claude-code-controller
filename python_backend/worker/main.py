"""Worker IPC service that wraps the in-process Claude code controller.

The worker is responsible for:
1. Accepting IPC commands over a Unix socket.
2. Translating commands into controller calls.
3. Broadcasting worker events to connected IPC clients.
4. Maintaining a mirrored in-memory session/agent/message state.
"""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
import logging
import signal
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ============================================================================
# Project-Specific
# ============================================================================
from python_backend.common.ipc_protocol import (
    IpcProtocolError,
    decode_message,
    encode_message,
    make_event,
    make_response,
)
from python_backend.common.settings import settings
from python_backend.worker.controller import ClaudeCodeController

LOGGER = logging.getLogger("ccc.worker")
MAX_MESSAGES_PER_AGENT = 500

MessagePayload = dict[str, Any]
AgentState = dict[str, Any]


class WorkerService:
    """Coordinate IPC command handling and controller event fan-out.

    Args:
        socket_path: Unix domain socket path used for IPC server binding.
    """

    def __init__(self, socket_path: Path) -> None:
        self.socket_path = socket_path
        self.server: asyncio.AbstractServer | None = None
        self.controller: ClaudeCodeController | None = None
        self.clients: set[asyncio.StreamWriter] = set()

        self.session: dict[str, Any] = {"initialized": False, "teamName": ""}
        self.agents: dict[str, AgentState] = {}
        self.messages: dict[str, list[MessagePayload]] = {}
        self.pending_approvals: dict[str, dict[str, Any]] = {}

    # ============================================================================
    # Lifecycle
    # ============================================================================
    async def start(self) -> None:
        """Start the worker IPC server on the configured socket path."""

        if self.socket_path.exists():
            self.socket_path.unlink()
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)

        self.server = await asyncio.start_unix_server(
            self._handle_client,
            path=str(self.socket_path),
        )
        LOGGER.info("Worker listening on unix://%s", self.socket_path)

    async def stop(self) -> None:
        """Stop controller, close client connections, and remove IPC socket."""

        if self.controller:
            await self.controller.shutdown()
            self.controller = None
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None
        for writer in list(self.clients):
            writer.close()
            await writer.wait_closed()
        self.clients.clear()
        if self.socket_path.exists():
            self.socket_path.unlink()

    # ============================================================================
    # IPC Command Handling
    # ============================================================================
    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Process IPC requests from a single client connection.

        Args:
            reader: Read stream for incoming newline-delimited JSON messages.
            writer: Write stream for IPC responses/events.
        """

        self.clients.add(writer)
        peer = writer.get_extra_info("peername")
        LOGGER.info("IPC client connected: %s", peer)

        try:
            while not reader.at_eof():
                raw_line = await reader.readline()
                if not raw_line:
                    break
                try:
                    request = decode_message(raw_line)
                except IpcProtocolError as err:
                    LOGGER.warning("Invalid IPC message: %s", err)
                    continue

                request_id = request.get("id")
                cmd = request.get("cmd")
                payload = request.get("payload") or {}

                if not request_id or not cmd:
                    continue

                try:
                    result = await self._dispatch(cmd, payload)
                    response = make_response(request_id, True, result=result)
                except Exception as err:
                    LOGGER.exception("IPC command failed: %s", cmd)
                    response = make_response(request_id, False, error=str(err))

                writer.write(encode_message(response))
                await writer.drain()
        finally:
            self.clients.discard(writer)
            writer.close()
            await writer.wait_closed()
            LOGGER.info("IPC client disconnected")

    async def _dispatch(self, cmd: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Route incoming command names to worker command handlers.

        Args:
            cmd: Command identifier.
            payload: Command payload object.

        Returns:
            dict[str, Any]: Result payload for IPC response.

        Raises:
            RuntimeError: If command name is unknown.
        """

        if cmd == "session.init":
            return await self._cmd_session_init(payload)
        if cmd == "session.shutdown":
            return await self._cmd_session_shutdown()
        if cmd == "session.status":
            return {
                **self.session,
                "agents": list(self.agents.values()),
            }
        if cmd == "agent.spawn":
            return await self._cmd_agent_spawn(payload)
        if cmd == "agent.send":
            return await self._cmd_agent_send(payload)
        if cmd == "agent.kill":
            return await self._cmd_agent_kill(payload)
        if cmd == "agent.shutdown":
            return await self._cmd_agent_shutdown(payload)
        if cmd == "agent.approve":
            return await self._cmd_agent_approve(payload)
        if cmd == "state.snapshot":
            return {
                "session": self.session,
                "agents": list(self.agents.values()),
                "messages": self.messages,
                "pendingApprovals": list(self.pending_approvals.values()),
            }
        if cmd == "health.ping":
            return {"ok": True}
        raise RuntimeError(f"Unknown command: {cmd}")

    # ----------------------------------------------------------------------------
    # Session Commands
    # ----------------------------------------------------------------------------
    async def _cmd_session_init(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Initialize a new controller session with optional auth/env settings.

        Args:
            payload: Session initialization options.

        Returns:
            dict[str, Any]: Current session status object.
        """

        if self.controller:
            await self.controller.shutdown()

        self.agents.clear()
        self.messages.clear()
        self.pending_approvals.clear()

        env: dict[str, str] = {
            "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1",
            **(payload.get("env") or {}),
        }
        if payload.get("apiKey"):
            env["ANTHROPIC_AUTH_TOKEN"] = payload["apiKey"]
        if payload.get("baseUrl"):
            env["ANTHROPIC_BASE_URL"] = payload["baseUrl"]

        self.controller = ClaudeCodeController(
            {
                "teamName": payload.get("teamName"),
                "cwd": payload.get("cwd"),
                "claudeBinary": payload.get("claudeBinary"),
                "env": env,
            }
        )
        self._wire_controller_events(self.controller)
        await self.controller.init()

        self.session = {
            "initialized": True,
            "teamName": self.controller.team_name,
        }
        await self._broadcast("session.initialized", {"teamName": self.controller.team_name})
        return self.session

    async def _cmd_session_shutdown(self) -> dict[str, Any]:
        """Shutdown current session and clear mirrored worker state.

        Returns:
            dict[str, Any]: Acknowledgement payload.
        """

        if self.controller:
            await self.controller.shutdown()
            self.controller = None

        self.session = {"initialized": False, "teamName": ""}
        self.agents.clear()
        self.messages.clear()
        self.pending_approvals.clear()

        await self._broadcast("session.shutdown", {})
        return {"ok": True}

    def _require_controller(self) -> ClaudeCodeController:
        """Return initialized controller or raise a runtime error.

        Returns:
            ClaudeCodeController: Active controller instance.

        Raises:
            RuntimeError: If session has not been initialized.
        """

        if not self.controller:
            raise RuntimeError("Controller not initialized")
        return self.controller

    # ----------------------------------------------------------------------------
    # Agent Commands
    # ----------------------------------------------------------------------------
    async def _cmd_agent_spawn(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Spawn an agent and register local state for status/message tracking.

        Args:
            payload: Agent spawn payload from IPC.

        Returns:
            dict[str, Any]: Agent state after successful spawn.

        Raises:
            RuntimeError: If `name` is missing.
        """

        ctrl = self._require_controller()
        name = payload.get("name")
        if not name:
            raise RuntimeError("name is required")

        permission_mode, allowed_tools = _normalize_permissions(payload.get("permissions"))

        previous_agent = self.agents.get(name)
        previous_messages = self.messages.get(name)
        info: AgentState = {
            "name": name,
            "type": payload.get("type") or "general-purpose",
            "model": payload.get("model"),
            "pid": None,
            "status": "running",
            "spawnedAt": int(asyncio.get_running_loop().time() * 1000),
        }
        self.agents[name] = info
        self.messages.setdefault(name, [])

        try:
            result = await ctrl.spawn_agent(
                {
                    "name": name,
                    "type": payload.get("type"),
                    "model": payload.get("model"),
                    "cwd": payload.get("cwd"),
                    "permissions": allowed_tools,
                    "permissionMode": permission_mode,
                    "env": self._merge_agent_env(payload),
                }
            )
        except Exception:
            if previous_agent is None:
                self.agents.pop(name, None)
            else:
                self.agents[name] = previous_agent
            if previous_messages is None:
                self.messages.pop(name, None)
            else:
                self.messages[name] = previous_messages
            raise

        info["pid"] = result.pid
        return dict(info)

    async def _cmd_agent_send(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send a user message to an agent and mirror it in local state.

        Args:
            payload: Send-message payload with `agent` and `message`.

        Returns:
            dict[str, Any]: Acknowledgement payload.

        Raises:
            RuntimeError: If required fields are missing.
        """

        ctrl = self._require_controller()
        agent = payload.get("agent")
        message = payload.get("message")
        if not agent:
            raise RuntimeError("agent is required")
        if not message:
            raise RuntimeError("message is required")

        await ctrl.send(agent, message, payload.get("summary"))

        msg = {
            "id": payload.get("messageId") or f"msg-{int(asyncio.get_running_loop().time() * 1000000)}",
            "from": "you",
            "text": message,
            "timestamp": payload.get("timestamp") or _iso_now(),
        }
        self._add_message(agent, msg)
        await self._broadcast("agent.message", {"agent": agent, "message": msg})
        return {"ok": True}

    async def _cmd_agent_kill(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Force-kill an agent process.

        Args:
            payload: Payload containing `agent`.

        Returns:
            dict[str, Any]: Acknowledgement payload.
        """

        ctrl = self._require_controller()
        name = payload.get("agent")
        if not name:
            raise RuntimeError("agent is required")
        await ctrl.kill_agent(name)
        return {"ok": True}

    async def _cmd_agent_shutdown(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Request graceful shutdown for an agent.

        Args:
            payload: Payload containing `agent`.

        Returns:
            dict[str, Any]: Acknowledgement payload.
        """

        ctrl = self._require_controller()
        name = payload.get("agent")
        if not name:
            raise RuntimeError("agent is required")
        await ctrl.send_shutdown_request(name)
        return {"ok": True}

    async def _cmd_agent_approve(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send plan or permission approval response to agent.

        Args:
            payload: Approval payload with request id and approval type.

        Returns:
            dict[str, Any]: Acknowledgement payload.

        Raises:
            RuntimeError: If required fields are missing or invalid.
        """

        ctrl = self._require_controller()
        name = payload.get("agent")
        request_id = payload.get("requestId")
        approval_type = payload.get("type")
        approve = payload.get("approve", True)

        if not name:
            raise RuntimeError("agent is required")
        if not request_id:
            raise RuntimeError("requestId is required")
        if approval_type not in {"plan", "permission"}:
            raise RuntimeError('type must be "plan" or "permission"')

        if approval_type == "plan":
            await ctrl.send_plan_approval(
                name,
                request_id,
                bool(approve),
                payload.get("feedback"),
            )
        else:
            await ctrl.send_permission_response(name, request_id, bool(approve))
        self.pending_approvals.pop(request_id, None)
        return {"ok": True}

    # ----------------------------------------------------------------------------
    # Controller Event Wiring
    # ----------------------------------------------------------------------------
    def _wire_controller_events(self, ctrl: ClaudeCodeController) -> None:
        """Subscribe to controller events and mirror them to IPC clients.

        Args:
            ctrl: Active controller instance.
        """

        async def on_spawned(name: str, pid: int) -> None:
            agent = self.agents.get(name)
            if agent:
                agent["pid"] = pid
                agent["status"] = "running"
                await self._broadcast("agent.spawned", {"agent": dict(agent)})

        async def on_exited(name: str, code: int | None) -> None:
            agent = self.agents.get(name)
            if agent:
                agent["status"] = "exited"
                agent["exitCode"] = code
            await self._broadcast("agent.exited", {"agent": name, "exitCode": code})

        async def on_idle(name: str, _details: dict[str, Any]) -> None:
            agent = self.agents.get(name)
            if agent and agent.get("status") != "exited":
                agent["status"] = "idle"
            msg = {
                "id": f"msg-{int(asyncio.get_running_loop().time() * 1000000)}",
                "from": name,
                "text": "Agent is idle (finished turn)",
                "timestamp": _iso_now(),
                "isSystem": True,
            }
            self._add_message(name, msg)
            await self._broadcast("agent.idle", {"agent": name})
            await self._broadcast("agent.message", {"agent": name, "message": msg})

        async def on_message(name: str, raw: dict[str, Any]) -> None:
            agent = self.agents.get(name)
            if agent and agent.get("status") != "exited":
                agent["status"] = "running"
            msg = {
                "id": f"msg-{int(asyncio.get_running_loop().time() * 1000000)}",
                "from": name,
                "text": raw.get("text", ""),
                "timestamp": raw.get("timestamp", _iso_now()),
                "summary": raw.get("summary"),
            }
            self._add_message(name, msg)
            await self._broadcast("agent.message", {"agent": name, "message": msg})

        async def on_shutdown_approved(name: str, _parsed: dict[str, Any]) -> None:
            await self._broadcast("agent.shutdown_approved", {"agent": name})

        async def on_plan(name: str, parsed: dict[str, Any]) -> None:
            approval = {
                "id": parsed.get("requestId"),
                "agent": name,
                "type": "plan",
                "timestamp": parsed.get("timestamp"),
                "planContent": parsed.get("planContent"),
            }
            approval_id = approval.get("id")
            if approval_id:
                self.pending_approvals[approval_id] = approval
            await self._broadcast("approval.plan", {"approval": approval})

        async def on_permission(name: str, parsed: dict[str, Any]) -> None:
            approval = {
                "id": parsed.get("requestId"),
                "agent": name,
                "type": "permission",
                "timestamp": parsed.get("timestamp"),
                "toolName": parsed.get("toolName"),
                "description": parsed.get("description"),
            }
            approval_id = approval.get("id")
            if approval_id:
                self.pending_approvals[approval_id] = approval
            await self._broadcast("approval.permission", {"approval": approval})

        async def on_error(err: Exception) -> None:
            await self._broadcast("error", {"message": str(err)})

        ctrl.on("agent:spawned", on_spawned)
        ctrl.on("agent:exited", on_exited)
        ctrl.on("idle", on_idle)
        ctrl.on("message", on_message)
        ctrl.on("shutdown:approved", on_shutdown_approved)
        ctrl.on("plan:approval_request", on_plan)
        ctrl.on("permission:request", on_permission)
        ctrl.on("error", on_error)

    # ----------------------------------------------------------------------------
    # State Helpers
    # ----------------------------------------------------------------------------
    async def _broadcast(self, event: str, payload: dict[str, Any]) -> None:
        """Broadcast an event to all connected IPC clients.

        Args:
            event: Worker event name.
            payload: Event payload object.
        """

        if not self.clients:
            return
        encoded = encode_message(make_event(event, payload))
        stale: list[asyncio.StreamWriter] = []
        for writer in list(self.clients):
            try:
                writer.write(encoded)
                await writer.drain()
            except Exception:
                stale.append(writer)
        for writer in stale:
            self.clients.discard(writer)
            writer.close()
            await writer.wait_closed()

    def _add_message(self, agent_name: str, msg: MessagePayload) -> None:
        """Append a message and enforce per-agent message retention cap.

        Args:
            agent_name: Agent name.
            msg: Message payload.
        """

        bucket = self.messages.setdefault(agent_name, [])
        bucket.append(msg)
        if len(bucket) > MAX_MESSAGES_PER_AGENT:
            del bucket[:-MAX_MESSAGES_PER_AGENT]

    def _merge_agent_env(self, payload: dict[str, Any]) -> dict[str, str] | None:
        """Merge per-agent environment settings from spawn payload.

        Args:
            payload: Spawn payload with optional env/api fields.

        Returns:
            dict[str, str] | None: Merged environment or None when empty.
        """

        env: dict[str, str] = dict(payload.get("env") or {})
        if payload.get("apiKey"):
            env["ANTHROPIC_AUTH_TOKEN"] = payload["apiKey"]
        if payload.get("baseUrl"):
            env["ANTHROPIC_BASE_URL"] = payload["baseUrl"]
        return env or None


def _normalize_permissions(
    permissions: Any,
) -> tuple[str | None, list[str] | None]:
    """Translate API permission input into controller spawn arguments.

    Args:
        permissions: Either preset string (`edit`/`plan`/`ask`) or tool list.

    Returns:
        tuple[str | None, list[str] | None]: Permission mode and allowed tools.
    """

    permission_mode: str | None = None
    allowed_tools: list[str] | None = None
    if isinstance(permissions, str):
        permission_mode = {
            "edit": "acceptEdits",
            "plan": "plan",
            "ask": "default",
        }.get(permissions)
    elif isinstance(permissions, list):
        allowed_tools = [perm for perm in permissions if isinstance(perm, str) and perm]
    return permission_mode, allowed_tools


def _iso_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format.

    Returns:
        str: UTC timestamp with timezone offset.
    """

    return datetime.now(timezone.utc).isoformat()


async def _run() -> None:
    """Run worker service until process receives a stop signal."""

    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    service = WorkerService(settings.socket_path)
    await service.start()

    stop_event = asyncio.Event()

    def _stop() -> None:
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            pass

    await stop_event.wait()
    await service.stop()


if __name__ == "__main__":
    asyncio.run(_run())
