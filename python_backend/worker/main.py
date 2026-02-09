from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path
from typing import Any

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


class WorkerService:
    def __init__(self, socket_path: Path) -> None:
        self.socket_path = socket_path
        self.server: asyncio.AbstractServer | None = None
        self.controller: ClaudeCodeController | None = None
        self.clients: set[asyncio.StreamWriter] = set()

        self.session: dict[str, Any] = {"initialized": False, "teamName": ""}
        self.agents: dict[str, dict[str, Any]] = {}
        self.messages: dict[str, list[dict[str, Any]]] = {}
        self.pending_approvals: dict[str, dict[str, Any]] = {}

    async def start(self) -> None:
        if self.socket_path.exists():
            self.socket_path.unlink()
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)

        self.server = await asyncio.start_unix_server(
            self._handle_client,
            path=str(self.socket_path),
        )
        LOGGER.info("Worker listening on unix://%s", self.socket_path)

    async def stop(self) -> None:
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

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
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

    async def _cmd_session_init(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.controller:
            await self.controller.shutdown()

        self.agents.clear()
        self.messages.clear()
        self.pending_approvals.clear()

        env = {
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
        if not self.controller:
            raise RuntimeError("Controller not initialized")
        return self.controller

    async def _cmd_agent_spawn(self, payload: dict[str, Any]) -> dict[str, Any]:
        ctrl = self._require_controller()
        name = payload.get("name")
        if not name:
            raise RuntimeError("name is required")

        permissions = payload.get("permissions")
        permission_mode = None
        allowed_tools: list[str] | None = None
        if isinstance(permissions, str):
            permission_mode = {
                "edit": "acceptEdits",
                "plan": "plan",
                "ask": "default",
            }.get(permissions)
        elif isinstance(permissions, list):
            allowed_tools = [perm for perm in permissions if isinstance(perm, str) and perm]

        previous_agent = self.agents.get(name)
        previous_messages = self.messages.get(name)
        info = {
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
        ctrl = self._require_controller()
        name = payload.get("agent")
        if not name:
            raise RuntimeError("agent is required")
        await ctrl.kill_agent(name)
        return {"ok": True}

    async def _cmd_agent_shutdown(self, payload: dict[str, Any]) -> dict[str, Any]:
        ctrl = self._require_controller()
        name = payload.get("agent")
        if not name:
            raise RuntimeError("agent is required")
        await ctrl.send_shutdown_request(name)
        return {"ok": True}

    async def _cmd_agent_approve(self, payload: dict[str, Any]) -> dict[str, Any]:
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

    def _wire_controller_events(self, ctrl: ClaudeCodeController) -> None:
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
            self.pending_approvals[approval["id"]] = approval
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
            self.pending_approvals[approval["id"]] = approval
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

    async def _broadcast(self, event: str, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        encoded = encode_message(make_event(event, payload))
        stale: list[asyncio.StreamWriter] = []
        for writer in self.clients:
            try:
                writer.write(encoded)
                await writer.drain()
            except Exception:
                stale.append(writer)
        for writer in stale:
            self.clients.discard(writer)
            writer.close()
            await writer.wait_closed()

    def _add_message(self, agent_name: str, msg: dict[str, Any]) -> None:
        bucket = self.messages.setdefault(agent_name, [])
        bucket.append(msg)
        if len(bucket) > MAX_MESSAGES_PER_AGENT:
            del bucket[:-MAX_MESSAGES_PER_AGENT]

    def _merge_agent_env(self, payload: dict[str, Any]) -> dict[str, str] | None:
        env: dict[str, str] = dict(payload.get("env") or {})
        if payload.get("apiKey"):
            env["ANTHROPIC_AUTH_TOKEN"] = payload["apiKey"]
        if payload.get("baseUrl"):
            env["ANTHROPIC_BASE_URL"] = payload["baseUrl"]
        return env or None


def _iso_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


async def _run() -> None:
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
