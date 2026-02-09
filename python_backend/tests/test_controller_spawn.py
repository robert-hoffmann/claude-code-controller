"""Controller spawn tests for member rollback behavior."""

from __future__ import annotations

import asyncio

import pytest

from python_backend.worker.controller import ClaudeCodeController


class TeamStub:
    """Minimal TeamManager stub for spawn rollback testing."""

    def __init__(self) -> None:
        self.session_id = "session-1"
        self.added_members: list[dict[str, object]] = []
        self.removed_names: list[str] = []

    async def add_member(self, member: dict[str, object]) -> None:
        """Record added member payload."""

        self.added_members.append(member)

    async def remove_member(self, name: str) -> None:
        """Record removed member name."""

        self.removed_names.append(name)


class ProcessStub:
    """Minimal ProcessManager stub that always fails spawn."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.spawn_calls: list[dict[str, object]] = []

    async def spawn(self, opts: dict[str, object]) -> int:
        """Record spawn call and raise configured error."""

        self.spawn_calls.append(opts)
        raise self.error


def test_spawn_agent_rolls_back_team_member_when_process_spawn_fails() -> None:
    """Controller should remove team member if process spawn fails."""

    controller = ClaudeCodeController({"teamName": "team-a"})
    controller.initialized = True

    team = TeamStub()
    process_error = RuntimeError("spawn failed")
    processes = ProcessStub(process_error)

    controller.team = team  # type: ignore[assignment]
    controller.processes = processes  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="spawn failed"):
        asyncio.run(controller.spawn_agent({"name": "agent-1"}))

    assert len(team.added_members) == 1
    assert team.removed_names == ["agent-1"]
    assert len(processes.spawn_calls) == 1
