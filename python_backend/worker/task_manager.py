"""Task-file persistence helpers scoped to a single team session."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
import json
from dataclasses import dataclass, field
from time import time
from typing import Any

# ============================================================================
# Project-Specific
# ============================================================================
from .team_manager import task_path, tasks_dir

TaskPayload = dict[str, Any]


@dataclass(slots=True)
class TaskManager:
    """Manage task JSON files for a team.

    Args:
        team_name: Team identifier used for task directory partitioning.
    """

    team_name: str
    next_id: int = field(default=1, init=False)

    async def init(self) -> None:
        """Initialize task directory and next task id counter."""

        directory = tasks_dir(self.team_name)
        directory.mkdir(parents=True, exist_ok=True)
        tasks = await self.list()
        if tasks:
            self.next_id = max(int(t["id"]) for t in tasks if "id" in t) + 1

    async def create(self, task: TaskPayload) -> str:
        """Create and persist a new task entry.

        Args:
            task: Task payload fields.

        Returns:
            str: Newly assigned task id.
        """

        task_id = str(self.next_id)
        self.next_id += 1
        full: TaskPayload = {
            "id": task_id,
            "subject": task["subject"],
            "description": task["description"],
            "activeForm": task.get("activeForm"),
            "owner": task.get("owner"),
            "status": task.get("status", "pending"),
            "blocks": task.get("blocks", []),
            "blockedBy": task.get("blockedBy", []),
            "metadata": task.get("metadata"),
        }
        self._write_task(full)
        return task_id

    async def get(self, task_id: str) -> TaskPayload:
        """Load a task by id.

        Args:
            task_id: Task identifier.

        Returns:
            dict[str, Any]: Parsed task payload.

        Raises:
            RuntimeError: If task file does not exist.
        """

        path = task_path(self.team_name, task_id)
        if not path.exists():
            raise RuntimeError(f"Task #{task_id} not found")
        return json.loads(path.read_text("utf-8"))

    async def update(self, task_id: str, updates: TaskPayload) -> TaskPayload:
        """Apply partial updates to an existing task and persist them.

        Args:
            task_id: Task identifier.
            updates: Partial task payload updates.

        Returns:
            dict[str, Any]: Updated task payload.
        """

        task = await self.get(task_id)
        task.update(updates)
        self._write_task(task)
        return task

    async def list(self) -> list[TaskPayload]:
        """List all tasks sorted by numeric id.

        Returns:
            list[dict[str, Any]]: Parsed task list.
        """

        directory = tasks_dir(self.team_name)
        if not directory.exists():
            return []
        tasks: list[TaskPayload] = []
        for file in directory.iterdir():
            if file.suffix != ".json":
                continue
            tasks.append(json.loads(file.read_text("utf-8")))
        return sorted(tasks, key=lambda t: int(t["id"]))

    async def delete(self, task_id: str) -> None:
        """Delete a task file if it exists.

        Args:
            task_id: Task identifier.
        """

        path = task_path(self.team_name, task_id)
        if path.exists():
            path.unlink()

    async def wait_for(
        self,
        task_id: str,
        target_status: str = "completed",
        timeout: float = 300.0,
        poll_interval: float = 1.0,
    ) -> TaskPayload:
        """Wait until a task reaches a target status.

        Args:
            task_id: Task identifier.
            target_status: Desired terminal status value.
            timeout: Maximum wait time in seconds.
            poll_interval: Seconds between task polls.

        Returns:
            dict[str, Any]: Task payload when desired status is reached.

        Raises:
            TimeoutError: If status is not reached within timeout.
        """

        deadline = time() + timeout
        while time() < deadline:
            task = await self.get(task_id)
            if task.get("status") == target_status:
                return task
            await asyncio.sleep(poll_interval)
        raise TimeoutError(f'Timeout waiting for task #{task_id} to reach "{target_status}"')

    def _write_task(self, task: TaskPayload) -> None:
        """Persist a task payload to disk.

        Args:
            task: Task payload containing `id`.
        """

        path = task_path(self.team_name, str(task["id"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(task, indent=4), "utf-8")
