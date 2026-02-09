from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from time import time
from uuid import uuid4


def claude_dir() -> Path:
    return Path.home() / ".claude"


def teams_dir() -> Path:
    return claude_dir() / "teams"


def team_dir(team_name: str) -> Path:
    return teams_dir() / team_name


def team_config_path(team_name: str) -> Path:
    return team_dir(team_name) / "config.json"


def inboxes_dir(team_name: str) -> Path:
    return team_dir(team_name) / "inboxes"


def inbox_path(team_name: str, agent_name: str) -> Path:
    return inboxes_dir(team_name) / f"{agent_name}.json"


def tasks_base_dir() -> Path:
    return claude_dir() / "tasks"


def tasks_dir(team_name: str) -> Path:
    return tasks_base_dir() / team_name


def task_path(team_name: str, task_id: str) -> Path:
    return tasks_dir(team_name) / f"{task_id}.json"


@dataclass(slots=True)
class TeamManager:
    team_name: str

    def __post_init__(self) -> None:
        self.session_id = str(uuid4())

    async def create(self, description: str | None = None, cwd: str | None = None) -> dict:
        team = team_dir(self.team_name)
        team.mkdir(parents=True, exist_ok=True)
        inboxes_dir(self.team_name).mkdir(parents=True, exist_ok=True)
        tasks_dir(self.team_name).mkdir(parents=True, exist_ok=True)

        now_ms = int(time() * 1000)
        lead_name = "controller"
        lead_agent_id = f"{lead_name}@{self.team_name}"
        config = {
            "name": self.team_name,
            "description": description,
            "createdAt": now_ms,
            "leadAgentId": lead_agent_id,
            "leadSessionId": self.session_id,
            "members": [
                {
                    "agentId": lead_agent_id,
                    "name": lead_name,
                    "agentType": "controller",
                    "joinedAt": now_ms,
                    "tmuxPaneId": "",
                    "cwd": cwd or str(Path.cwd()),
                    "subscriptions": [],
                }
            ],
        }
        self._write_config(config)
        return config

    async def add_member(self, member: dict) -> None:
        config = await self.get_config()
        config["members"] = [m for m in config["members"] if m.get("name") != member.get("name")]
        config["members"].append(member)
        self._write_config(config)

    async def remove_member(self, name: str) -> None:
        config = await self.get_config()
        config["members"] = [m for m in config["members"] if m.get("name") != name]
        self._write_config(config)

    async def get_config(self) -> dict:
        path = team_config_path(self.team_name)
        if not path.exists():
            raise RuntimeError(f'Team "{self.team_name}" does not exist (no config.json)')
        return json.loads(path.read_text("utf-8"))

    def exists(self) -> bool:
        return team_config_path(self.team_name).exists()

    async def destroy(self) -> None:
        tdir = team_dir(self.team_name)
        tasks = tasks_dir(self.team_name)
        if tdir.exists():
            shutil.rmtree(tdir, ignore_errors=True)
        if tasks.exists():
            shutil.rmtree(tasks, ignore_errors=True)

    def _write_config(self, config: dict) -> None:
        path = team_config_path(self.team_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2), "utf-8")
