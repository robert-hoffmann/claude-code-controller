from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

from python_backend.worker.main import WorkerService


class FakeController:
    def __init__(self, *, pid: int = 1234) -> None:
        self.pid = pid
        self.last_spawn_opts: dict[str, Any] | None = None
        self._handlers: dict[str, Callable[..., Awaitable[None]]] = {}

    def on(self, event: str, handler: Callable[..., Awaitable[None]]) -> None:
        self._handlers[event] = handler

    async def spawn_agent(self, opts: dict[str, Any]) -> Any:
        self.last_spawn_opts = opts
        on_spawned = self._handlers.get("agent:spawned")
        if on_spawned:
            await on_spawned(opts["name"], self.pid)
        return SimpleNamespace(pid=self.pid)


def test_spawn_normalizes_permission_preset_string() -> None:
    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController()
    service.controller = controller
    service._wire_controller_events(controller)

    result = asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-1",
                "type": "general-purpose",
                "permissions": "full",
            }
        )
    )

    assert controller.last_spawn_opts is not None
    assert controller.last_spawn_opts["permissionMode"] is None
    assert controller.last_spawn_opts["permissions"] is None
    assert result["pid"] == 1234


def test_spawn_broadcasts_event_when_spawn_callback_arrives_early() -> None:
    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController(pid=777)
    service.controller = controller

    broadcasts: list[tuple[str, dict[str, Any]]] = []

    async def capture(event: str, payload: dict[str, Any]) -> None:
        broadcasts.append((event, payload))

    service._broadcast = capture  # type: ignore[method-assign]
    service._wire_controller_events(controller)

    asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-2",
                "type": "general-purpose",
                "permissions": "edit",
            }
        )
    )

    assert broadcasts
    event, payload = broadcasts[0]
    assert event == "agent.spawned"
    assert payload["agent"]["name"] == "agent-2"
    assert payload["agent"]["pid"] == 777


def test_spawn_forwards_permissions_array_as_allowed_tools() -> None:
    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController()
    service.controller = controller
    service._wire_controller_events(controller)

    asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-3",
                "permissions": ["Read", "Write"],
            }
        )
    )

    assert controller.last_spawn_opts is not None
    assert controller.last_spawn_opts["permissionMode"] is None
    assert controller.last_spawn_opts["permissions"] == ["Read", "Write"]
