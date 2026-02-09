"""Worker spawn command tests for permission normalization and rollback paths."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

from python_backend.worker.main import WorkerService


class FakeController:
    """Small in-memory controller test double for spawn tests."""

    def __init__(self, *, pid: int = 1234, should_fail: bool = False) -> None:
        """Initialize fake controller with configurable spawn behavior."""

        self.pid = pid
        self.should_fail = should_fail
        self.last_spawn_opts: dict[str, Any] | None = None
        self._handlers: dict[str, Callable[..., Awaitable[None]]] = {}

    def on(self, event: str, handler: Callable[..., Awaitable[None]]) -> None:
        """Register event handler callback."""

        self._handlers[event] = handler

    async def spawn_agent(self, opts: dict[str, Any]) -> Any:
        """Record spawn options and optionally simulate failure."""

        self.last_spawn_opts = opts
        if self.should_fail:
            raise RuntimeError("spawn failed")
        on_spawned = self._handlers.get("agent:spawned")
        if on_spawned:
            await on_spawned(opts["name"], self.pid)
        return SimpleNamespace(pid=self.pid)


def test_spawn_normalizes_permission_preset_string() -> None:
    """Unknown permission preset strings should not map to permission mode/tools."""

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
    """Worker should broadcast spawn event when controller callback fires inline."""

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
    """Permission arrays should be forwarded as allowed tool names."""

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


def test_spawn_maps_ask_permissions_to_default_mode() -> None:
    """`ask` preset should map to controller `default` permission mode."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController()
    service.controller = controller
    service._wire_controller_events(controller)

    asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-ask",
                "permissions": "ask",
            }
        )
    )

    assert controller.last_spawn_opts is not None
    assert controller.last_spawn_opts["permissionMode"] == "default"
    assert controller.last_spawn_opts["permissions"] is None


def test_spawn_maps_plan_permissions_to_plan_mode() -> None:
    """`plan` preset should map to controller `plan` permission mode."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController()
    service.controller = controller
    service._wire_controller_events(controller)

    asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-plan",
                "permissions": "plan",
            }
        )
    )

    assert controller.last_spawn_opts is not None
    assert controller.last_spawn_opts["permissionMode"] == "plan"
    assert controller.last_spawn_opts["permissions"] is None


def test_spawn_ignores_unknown_permission_preset() -> None:
    """Unknown permission preset strings should not set permission mode/tools."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController()
    service.controller = controller
    service._wire_controller_events(controller)

    asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-custom",
                "permissions": "custom",
            }
        )
    )

    assert controller.last_spawn_opts is not None
    assert controller.last_spawn_opts["permissionMode"] is None
    assert controller.last_spawn_opts["permissions"] is None


def test_spawn_filters_non_string_permissions_from_array() -> None:
    """Permission arrays should drop empty/non-string values."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))
    controller = FakeController()
    service.controller = controller
    service._wire_controller_events(controller)

    asyncio.run(
        service._cmd_agent_spawn(
            {
                "name": "agent-list-filter",
                "permissions": ["Read", "", None, 1, "Write"],  # type: ignore[list-item]
            }
        )
    )

    assert controller.last_spawn_opts is not None
    assert controller.last_spawn_opts["permissionMode"] is None
    assert controller.last_spawn_opts["permissions"] == ["Read", "Write"]


def test_spawn_rolls_back_state_when_spawn_fails_without_previous_agent() -> None:
    """Spawn failures should rollback inserted state for new agents."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))
    service.controller = FakeController(should_fail=True)

    try:
        asyncio.run(service._cmd_agent_spawn({"name": "agent-fail"}))
    except RuntimeError:
        pass
    else:
        raise AssertionError("Expected spawn failure")

    assert "agent-fail" not in service.agents
    assert "agent-fail" not in service.messages


def test_spawn_restores_previous_state_when_spawn_fails() -> None:
    """Spawn failures should restore previous state for existing agents."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))
    service.controller = FakeController(should_fail=True)
    service.agents["agent-existing"] = {
        "name": "agent-existing",
        "status": "idle",
        "pid": 44,
    }
    service.messages["agent-existing"] = [{"id": "m1", "text": "old"}]

    try:
        asyncio.run(service._cmd_agent_spawn({"name": "agent-existing"}))
    except RuntimeError:
        pass
    else:
        raise AssertionError("Expected spawn failure")

    assert service.agents["agent-existing"]["status"] == "idle"
    assert service.agents["agent-existing"]["pid"] == 44
    assert service.messages["agent-existing"] == [{"id": "m1", "text": "old"}]
