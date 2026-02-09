from __future__ import annotations

import asyncio
import json
import shlex
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import uuid4

from .inbox import parse_message, read_unread, write_inbox
from .inbox_poller import InboxPoller, PollEvent
from .process_manager import ProcessManager
from .task_manager import TaskManager
from .team_manager import TeamManager

EventHandler = Callable[..., Awaitable[None] | None]

PROTOCOL_ONLY_TYPES = {
    "shutdown_approved",
    "plan_approval_response",
    "permission_response",
    "task_completed",
    "sandbox_permission_request",
    "sandbox_permission_response",
}

AGENT_COLORS = [
    "#00FF00",
    "#00BFFF",
    "#FF6347",
    "#FFD700",
    "#DA70D6",
    "#40E0D0",
    "#FF69B4",
    "#7B68EE",
]


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class SpawnAgentResult:
    name: str
    pid: int | None


class ClaudeCodeController:
    def __init__(self, opts: dict[str, Any] | None = None) -> None:
        opts = opts or {}
        self.team_name = opts.get("teamName") or f"ctrl-{str(uuid4())[:8]}"
        self.cwd = opts.get("cwd")
        self.claude_binary = opts.get("claudeBinary") or "claude"
        self.default_env = opts.get("env") or {}
        self.initialized = False
        self.color_index = 0

        self.team = TeamManager(self.team_name)
        self.tasks = TaskManager(self.team_name)
        self.processes = ProcessManager(on_exit=self._on_process_exit)
        self.poller = InboxPoller(
            self.team_name,
            "controller",
            self._handle_poll_events,
            poll_interval=0.5,
        )

        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)

    def on(self, event: str, handler: EventHandler) -> None:
        self._handlers[event].append(handler)

    def off(self, event: str, handler: EventHandler) -> None:
        if event in self._handlers:
            self._handlers[event] = [h for h in self._handlers[event] if h is not handler]

    async def emit(self, event: str, *args: Any) -> None:
        handlers = list(self._handlers.get(event, []))
        for handler in handlers:
            try:
                result = handler(*args)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as err:
                if event != "error":
                    await self.emit("error", err)

    async def init(self) -> "ClaudeCodeController":
        if self.initialized:
            return self
        await self.team.create(cwd=self.cwd)
        await self.tasks.init()
        self.poller.start()
        self.initialized = True
        return self

    async def shutdown(self) -> None:
        if not self.initialized:
            return

        running = self.processes.running_agents()
        for name in running:
            try:
                await self.send_shutdown_request(name)
            except Exception:
                pass

        # give agents a short window to exit gracefully
        await asyncio.sleep(1.0)
        await self.processes.kill_all()
        await self.poller.stop()
        await self.team.destroy()
        self.initialized = False

    async def spawn_agent(self, opts: dict[str, Any]) -> SpawnAgentResult:
        self._ensure_initialized()
        name = opts["name"]
        agent_id = f"{name}@{self.team_name}"
        color = AGENT_COLORS[self.color_index % len(AGENT_COLORS)]
        self.color_index += 1
        cwd = opts.get("cwd") or self.cwd

        member = {
            "agentId": agent_id,
            "name": name,
            "agentType": opts.get("type") or "general-purpose",
            "model": opts.get("model"),
            "prompt": opts.get("prompt"),
            "color": color,
            "planModeRequired": False,
            "backendType": "in-process",
            "joinedAt": int(datetime.now(timezone.utc).timestamp() * 1000),
            "tmuxPaneId": "",
            "cwd": cwd,
            "subscriptions": [],
        }
        await self.team.add_member(member)

        merged_env = None
        if self.default_env or opts.get("env"):
            merged_env = {**self.default_env, **(opts.get("env") or {})}

        pid = await self.processes.spawn(
            {
                "teamName": self.team_name,
                "agentName": name,
                "agentId": agent_id,
                "agentType": opts.get("type") or "general-purpose",
                "model": opts.get("model"),
                "cwd": cwd,
                "parentSessionId": self.team.session_id,
                "color": color,
                "claudeBinary": self.claude_binary,
                "permissions": opts.get("permissions"),
                "permissionMode": opts.get("permissionMode"),
                "env": merged_env,
            }
        )

        await self.emit("agent:spawned", name, pid or 0)
        return SpawnAgentResult(name=name, pid=pid)

    async def send(self, agent_name: str, message: str, summary: str | None = None) -> None:
        self._ensure_initialized()
        write_inbox(
            self.team_name,
            agent_name,
            {
                "from": "controller",
                "text": message,
                "timestamp": iso_now(),
                "summary": summary,
            },
        )

    async def send_shutdown_request(self, agent_name: str) -> None:
        request_id = f"shutdown-{int(datetime.now(timezone.utc).timestamp() * 1000)}@{agent_name}"
        msg = json.dumps(
            {
                "type": "shutdown_request",
                "requestId": request_id,
                "from": "controller",
                "reason": "Controller shutdown requested",
                "timestamp": iso_now(),
            }
        )
        await self.send(agent_name, msg)

    async def send_plan_approval(
        self,
        agent_name: str,
        request_id: str,
        approve: bool,
        feedback: str | None = None,
    ) -> None:
        msg = json.dumps(
            {
                "type": "plan_approval_response",
                "requestId": request_id,
                "from": "controller",
                "approved": approve,
                "feedback": feedback,
                "timestamp": iso_now(),
            }
        )
        await self.send(agent_name, msg)

    async def send_permission_response(
        self,
        agent_name: str,
        request_id: str,
        approve: bool,
    ) -> None:
        msg = json.dumps(
            {
                "type": "permission_response",
                "requestId": request_id,
                "from": "controller",
                "approved": approve,
                "timestamp": iso_now(),
            }
        )
        await self.send(agent_name, msg)

    async def kill_agent(self, name: str) -> None:
        await self.processes.kill(name)
        await self.team.remove_member(name)

    def is_agent_running(self, name: str) -> bool:
        return self.processes.is_running(name)

    def get_claude_version(self) -> str | None:
        try:
            out = subprocess.check_output(
                [self.claude_binary, "--version"],
                stderr=subprocess.STDOUT,
                timeout=5,
                text=True,
            )
            return out.strip()
        except Exception:
            return None

    def verify_compatibility(self) -> dict[str, Any]:
        version = self.get_claude_version()
        return {"compatible": version is not None, "version": version}

    async def receive(
        self,
        agent_name: str,
        timeout: float = 60.0,
        poll_interval: float = 0.5,
        all_messages: bool = False,
    ) -> list[dict[str, Any]]:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            unread = read_unread(self.team_name, "controller")
            from_agent = [m for m in unread if m.get("from") == agent_name]
            if from_agent:
                meaningful = []
                idle = []
                for msg in from_agent:
                    parsed = parse_message(msg)
                    if parsed.get("type") == "idle_notification":
                        idle.append(msg)
                    elif parsed.get("type") not in PROTOCOL_ONLY_TYPES:
                        meaningful.append(msg)
                if meaningful:
                    return meaningful if all_messages else [meaningful[0]]
                if idle:
                    return idle if all_messages else [idle[0]]
            await asyncio.sleep(poll_interval)
        raise TimeoutError(f'Timeout waiting for message from "{agent_name}"')

    async def _handle_poll_events(self, events: list[PollEvent]) -> None:
        for event in events:
            raw = event.raw
            parsed = event.parsed
            ptype = parsed.get("type")

            if ptype == "idle_notification":
                await self.emit("idle", raw.get("from"), parsed)
            elif ptype == "shutdown_approved":
                await self.emit("shutdown:approved", raw.get("from"), parsed)
            elif ptype == "plan_approval_request":
                await self.emit("plan:approval_request", raw.get("from"), parsed)
            elif ptype == "permission_request":
                await self.emit("permission:request", raw.get("from"), parsed)
            else:
                await self.emit("message", raw.get("from"), raw)

    async def _on_process_exit(
        self,
        name: str,
        code: int | None,
        signal_code: int | None,
    ) -> None:
        _ = signal_code
        await self.emit("agent:exited", name, code)

    def _ensure_initialized(self) -> None:
        if not self.initialized:
            raise RuntimeError("Controller not initialized. Call init() first.")
