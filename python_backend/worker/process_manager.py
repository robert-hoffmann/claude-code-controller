"""Process supervision utilities for spawned Claude teammate agents."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
import os
import shutil
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

# ============================================================================
# Third-Party Packages
# ============================================================================
import pexpect


@dataclass(slots=True)
class ManagedProcess:
    """Tracked process metadata for an active agent.

    Attributes:
        name: Agent name.
        child: Active pexpect child process.
        watcher: Background task that monitors process exit.
    """

    name: str
    child: pexpect.spawn
    watcher: asyncio.Task[None]


class ProcessManager:
    """Spawn, watch, and terminate agent processes.

    Args:
        on_exit: Async callback notified when a process exits.
    """

    def __init__(
        self,
        on_exit: Callable[[str, int | None, int | None], Awaitable[None]],
    ) -> None:
        self._processes: dict[str, ManagedProcess] = {}
        self._on_exit = on_exit

    def _resolve_binary(self, binary: str) -> str:
        """Resolve command name to executable path when available.

        Args:
            binary: Command name or absolute path.

        Returns:
            str: Resolved executable path or original input.
        """

        if binary.startswith("/"):
            return binary
        resolved = shutil.which(binary)
        return resolved or binary

    async def spawn(self, opts: dict[str, Any]) -> int | None:
        """Spawn a new Claude teammate process.

        Args:
            opts: Process options mirrored from controller spawn payload.

        Returns:
            int | None: Child PID when available.
        """

        binary = self._resolve_binary(opts.get("claudeBinary") or "claude")
        args: list[str] = [
            "--teammate-mode",
            opts.get("teammateMode") or "auto",
            "--agent-id",
            opts["agentId"],
            "--agent-name",
            opts["agentName"],
            "--team-name",
            opts["teamName"],
        ]

        if opts.get("agentType"):
            args.extend(["--agent-type", opts["agentType"]])
        if opts.get("color"):
            args.extend(["--agent-color", opts["color"]])
        if opts.get("parentSessionId"):
            args.extend(["--parent-session-id", opts["parentSessionId"]])
        if opts.get("model"):
            args.extend(["--model", opts["model"]])
        if opts.get("permissionMode"):
            args.extend(["--permission-mode", opts["permissionMode"]])
        if opts.get("permissions"):
            for permission in opts["permissions"]:
                args.extend(["--allowedTools", permission])

        cwd = opts.get("cwd") or str(Path.cwd())
        env = {
            **os.environ,
            "CLAUDECODE": "1",
            "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1",
            **(opts.get("env") or {}),
        }

        child = pexpect.spawn(
            binary,
            args,
            cwd=cwd,
            env=env,
            encoding="utf-8",
            codec_errors="replace",
            echo=False,
        )
        child.delaybeforesend = 0

        name = opts["agentName"]
        watcher = asyncio.create_task(self._watch(name), name=f"proc-watch:{name}")
        self._processes[name] = ManagedProcess(name=name, child=child, watcher=watcher)
        return child.pid

    async def _watch(self, name: str) -> None:
        """Watch process liveness and fire on-exit callback.

        Args:
            name: Agent name used as process map key.
        """

        managed = self._processes.get(name)
        if not managed:
            return

        child = managed.child
        try:
            while child.isalive():
                try:
                    child.read_nonblocking(size=4096, timeout=0)
                except pexpect.exceptions.TIMEOUT:
                    pass
                except pexpect.exceptions.EOF:
                    break
                await asyncio.sleep(0.1)
        finally:
            exit_code = child.exitstatus
            signal_code = child.signalstatus
            self._processes.pop(name, None)
            await self._on_exit(name, exit_code, signal_code)

    def get(self, name: str) -> ManagedProcess | None:
        """Fetch tracked process metadata by agent name.

        Args:
            name: Agent name.

        Returns:
            ManagedProcess | None: Process metadata when tracked.
        """

        return self._processes.get(name)

    def get_pid(self, name: str) -> int | None:
        """Fetch PID for a tracked agent process.

        Args:
            name: Agent name.

        Returns:
            int | None: Process id when tracked.
        """

        proc = self._processes.get(name)
        if not proc:
            return None
        return proc.child.pid

    def is_running(self, name: str) -> bool:
        """Check whether a tracked process is alive.

        Args:
            name: Agent name.

        Returns:
            bool: `True` when process exists and is alive.
        """

        proc = self._processes.get(name)
        return bool(proc and proc.child.isalive())

    async def kill(self, name: str, sig: str = "SIGTERM", timeout: float = 5.0) -> None:
        """Stop a process gracefully, then force terminate if needed.

        Args:
            name: Agent name.
            sig: Signal name for graceful shutdown.
            timeout: Seconds to wait before force terminate.
        """

        managed = self._processes.get(name)
        if not managed:
            return

        child = managed.child
        sig_obj = getattr(signal, sig, signal.SIGTERM)
        try:
            if child.pid:
                os.kill(child.pid, sig_obj)
        except ProcessLookupError:
            return

        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if not child.isalive():
                return
            await asyncio.sleep(0.1)

        try:
            child.terminate(force=True)
        except Exception:
            pass

    async def kill_all(self) -> None:
        """Kill all tracked processes concurrently."""

        await asyncio.gather(*(self.kill(name) for name in list(self._processes.keys())))

    def running_agents(self) -> list[str]:
        """Return names for agents whose processes are currently alive.

        Returns:
            list[str]: Running agent names.
        """

        return [name for name in self._processes.keys() if self.is_running(name)]
