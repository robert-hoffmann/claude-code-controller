from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Any

from .team_manager import task_path, tasks_dir


@dataclass(slots=True)
class TaskManager:
    team_name: str
    next_id: int = field(default=1, init=False)

    async def init(self) -> None:
        directory = tasks_dir(self.team_name)
        directory.mkdir(parents=True, exist_ok=True)
        tasks = await self.list()
        if tasks:
            self.next_id = max(int(t["id"]) for t in tasks if "id" in t) + 1

    async def create(self, task: dict[str, Any]) -> str:
        task_id = str(self.next_id)
        self.next_id += 1
        full = {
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

    async def get(self, task_id: str) -> dict[str, Any]:
        path = task_path(self.team_name, task_id)
        if not path.exists():
            raise RuntimeError(f"Task #{task_id} not found")
        return json.loads(path.read_text("utf-8"))

    async def update(self, task_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        task = await self.get(task_id)
        task.update(updates)
        self._write_task(task)
        return task

    async def list(self) -> list[dict[str, Any]]:
        directory = tasks_dir(self.team_name)
        if not directory.exists():
            return []
        tasks: list[dict[str, Any]] = []
        for file in directory.iterdir():
            if file.suffix != ".json":
                continue
            tasks.append(json.loads(file.read_text("utf-8")))
        return sorted(tasks, key=lambda t: int(t["id"]))

    async def delete(self, task_id: str) -> None:
        path = task_path(self.team_name, task_id)
        if path.exists():
            path.unlink()

    async def wait_for(
        self,
        task_id: str,
        target_status: str = "completed",
        timeout: float = 300.0,
        poll_interval: float = 1.0,
    ) -> dict[str, Any]:
        deadline = time() + timeout
        while time() < deadline:
            task = await self.get(task_id)
            if task.get("status") == target_status:
                return task
            await asyncio.sleep(poll_interval)
        raise TimeoutError(f'Timeout waiting for task #{task_id} to reach "{target_status}"')

    def _write_task(self, task: dict[str, Any]) -> None:
        path = task_path(self.team_name, str(task["id"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(task, indent=4), "utf-8")
