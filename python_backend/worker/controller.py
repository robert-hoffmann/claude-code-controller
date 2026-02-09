"""Controller orchestration for agent lifecycle, inbox polling, and events.

This module provides the in-process controller used by the worker service.
It is responsible for:
1. Session/team initialization and cleanup.
2. Agent spawn/kill/shutdown commands.
3. Inbox polling and protocol-event translation.
4. Event emission to higher-level worker handlers.
"""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
import json
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import uuid4

# ============================================================================
# Project-Specific
# ============================================================================
from .inbox import parse_message, read_unread, write_inbox
from .inbox_poller import InboxPoller, PollEvent
from .process_manager import ProcessManager
from .task_manager import TaskManager
from .team_manager import TeamManager

EventHandler = Callable[..., Awaitable[None] | None]
MessagePayload = dict[str, Any]
SpawnOptions = dict[str, Any]

PROTOCOL_ONLY_TYPES: frozenset[str] = frozenset(
    {
        "shutdown_approved",
        "plan_approval_response",
        "permission_response",
        "task_completed",
        "sandbox_permission_request",
        "sandbox_permission_response",
    }
)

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
    """Return the current UTC timestamp in ISO-8601 format.

    Returns:
        str: UTC timestamp with timezone offset.
    """

    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class SpawnAgentResult:
    """Normalized return payload for agent spawn operations.

    Attributes:
        name: Agent display name.
        pid: Process identifier assigned by the operating system.
    """

    name: str
    pid: int | None


class ClaudeCodeController:
    """Manage a teammate session and child agent processes.

    Args:
        opts: Optional controller configuration.
            teamName: Existing or generated team identifier.
            cwd: Working directory for team/session files.
            claudeBinary: Binary name/path for the agent process.
            env: Default environment variables to merge on spawn.

    Raises:
        RuntimeError: When operations that require initialization are called
            before `init`.
    """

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

    # ============================================================================
    # Event Registration
    # ============================================================================
    def on(self, event: str, handler: EventHandler) -> None:
        """Register a listener for a controller event.

        Args:
            event: Event name.
            handler: Callback invoked with event payload arguments.
        """

        self._handlers[event].append(handler)

    def off(self, event: str, handler: EventHandler) -> None:
        """Remove a listener previously registered with `on`.

        Args:
            event: Event name.
            handler: Callback instance to remove.
        """

        if event in self._handlers:
            self._handlers[event] = [h for h in self._handlers[event] if h is not handler]

    async def emit(self, event: str, *args: Any) -> None:
        """Emit an event to all listeners.

        Args:
            event: Event name to emit.
            *args: Positional payload arguments forwarded to listeners.

        Raises:
            Exception: Re-emits listener failures through `error` event.
        """

        handlers = list(self._handlers.get(event, []))
        for handler in handlers:
            try:
                result = handler(*args)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as err:
                if event != "error":
                    await self.emit("error", err)

    # ============================================================================
    # Lifecycle
    # ============================================================================
    async def init(self) -> ClaudeCodeController:
        """Initialize the controller session and start inbox polling.

        Returns:
            ClaudeCodeController: The initialized controller instance.
        """

        if self.initialized:
            return self
        await self.team.create(cwd=self.cwd)
        await self.tasks.init()
        self.poller.start()
        self.initialized = True
        return self

    async def shutdown(self) -> None:
        """Stop all managed agents and tear down session resources.

        This method:
        1. Requests graceful agent shutdown.
        2. Waits briefly for clean exits.
        3. Force-kills remaining processes.
        4. Stops polling and destroys team/task files.
        """

        if not self.initialized:
            return

        running = self.processes.running_agents()
        for name in running:
            try:
                await self.send_shutdown_request(name)
            except Exception:
                pass

        await asyncio.sleep(1.0)
        await self.processes.kill_all()
        await self.poller.stop()
        await self.team.destroy()
        self.initialized = False

    # ============================================================================
    # Agent Commands
    # ============================================================================
    async def spawn_agent(self, opts: SpawnOptions) -> SpawnAgentResult:
        """Spawn a new teammate agent process and register team metadata.

        Args:
            opts: Agent spawn options accepted by process manager.

        Returns:
            SpawnAgentResult: Spawned agent identity and process id.
        """

        self._ensure_initialized()
        name = opts["name"]
        agent_id = f"{name}@{self.team_name}"
        color = AGENT_COLORS[self.color_index % len(AGENT_COLORS)]
        self.color_index += 1
        cwd = opts.get("cwd") or self.cwd

        member: MessagePayload = {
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

        merged_env: dict[str, str] | None = None
        if self.default_env or opts.get("env"):
            merged_env = {**self.default_env, **(opts.get("env") or {})}

        try:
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
        except Exception:
            # Keep team membership consistent when process creation fails.
            try:
                await self.team.remove_member(name)
            except Exception:
                pass
            raise

        await self.emit("agent:spawned", name, pid or 0)
        return SpawnAgentResult(name=name, pid=pid)

    async def send(self, agent_name: str, message: str, summary: str | None = None) -> None:
        """Send an inbox message to a specific agent.

        Args:
            agent_name: Recipient agent name.
            message: Raw message text.
            summary: Optional short summary for UI display.
        """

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
        """Send a structured shutdown request to an agent.

        Args:
            agent_name: Target agent name.
        """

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
        """Send a plan approval decision to an agent.

        Args:
            agent_name: Target agent name.
            request_id: Correlation id from plan approval request.
            approve: Decision flag.
            feedback: Optional textual feedback for rejected plans.
        """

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
        """Send a tool-permission approval decision to an agent.

        Args:
            agent_name: Target agent name.
            request_id: Correlation id from permission request.
            approve: Decision flag.
        """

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
        """Kill a running agent and remove it from team membership.

        Args:
            name: Agent name.
        """

        await self.processes.kill(name)
        await self.team.remove_member(name)

    def is_agent_running(self, name: str) -> bool:
        """Check whether a specific agent process is still alive.

        Args:
            name: Agent name.

        Returns:
            bool: `True` when the process exists and is alive.
        """

        return self.processes.is_running(name)

    # ============================================================================
    # Compatibility and Message Retrieval
    # ============================================================================
    def get_claude_version(self) -> str | None:
        """Read the installed Claude CLI version.

        Returns:
            str | None: Version string when available, otherwise `None`.
        """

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
        """Verify whether the configured Claude binary is executable.

        Returns:
            dict[str, Any]: Compatibility status and discovered version.
        """

        version = self.get_claude_version()
        return {"compatible": version is not None, "version": version}

    async def receive(
        self,
        agent_name: str,
        timeout: float = 60.0,
        poll_interval: float = 0.5,
        all_messages: bool = False,
    ) -> list[MessagePayload]:
        """Poll unread inbox messages and return the next relevant payload.

        Relevance order:
        1. Meaningful messages (non-protocol-only).
        2. Idle notifications.

        Args:
            agent_name: Sender agent to filter by.
            timeout: Maximum wait time in seconds.
            poll_interval: Delay between unread polls in seconds.
            all_messages: Whether to return all matching messages.

        Returns:
            list[dict[str, Any]]: Selected message payloads.

        Raises:
            TimeoutError: If no matching messages arrive before timeout.
        """

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            unread = read_unread(self.team_name, "controller")
            from_agent = [m for m in unread if m.get("from") == agent_name]
            if from_agent:
                meaningful: list[MessagePayload] = []
                idle: list[MessagePayload] = []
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

    # ============================================================================
    # Internal Event Plumbing
    # ============================================================================
    async def _handle_poll_events(self, events: list[PollEvent]) -> None:
        """Translate inbox poll events into controller-level events.

        Args:
            events: Newly polled unread inbox messages.
        """

        for event in events:
            raw = event.raw
            parsed = event.parsed
            parsed_type = parsed.get("type")

            if parsed_type == "idle_notification":
                await self.emit("idle", raw.get("from"), parsed)
            elif parsed_type == "shutdown_approved":
                await self.emit("shutdown:approved", raw.get("from"), parsed)
            elif parsed_type == "plan_approval_request":
                await self.emit("plan:approval_request", raw.get("from"), parsed)
            elif parsed_type == "permission_request":
                await self.emit("permission:request", raw.get("from"), parsed)
            else:
                await self.emit("message", raw.get("from"), raw)

    async def _on_process_exit(
        self,
        name: str,
        code: int | None,
        signal_code: int | None,
    ) -> None:
        """Forward process-exit notifications through controller events.

        Args:
            name: Agent name.
            code: Exit code if available.
            signal_code: Signal number if process exited from signal.
        """

        _ = signal_code
        await self.emit("agent:exited", name, code)

    def _ensure_initialized(self) -> None:
        """Ensure the controller has been initialized.

        Raises:
            RuntimeError: If `init` has not yet been called.
        """

        if not self.initialized:
            raise RuntimeError("Controller not initialized. Call init() first.")
