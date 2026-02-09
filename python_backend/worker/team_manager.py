"""Team/session file layout helpers and team config management."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Any
from uuid import uuid4


def claude_dir() -> Path:
    """Return the base Claude data directory in the user's home.

    Returns:
        Path: `~/.claude` directory path.
    """

    return Path.home() / ".claude"


def teams_dir() -> Path:
    """Return the teams base directory.

    Returns:
        Path: Team directory root.
    """

    return claude_dir() / "teams"


def team_dir(team_name: str) -> Path:
    """Return directory path for a specific team.

    Args:
        team_name: Team identifier.

    Returns:
        Path: Team directory path.
    """

    return teams_dir() / team_name


def team_config_path(team_name: str) -> Path:
    """Return config file path for a specific team.

    Args:
        team_name: Team identifier.

    Returns:
        Path: Team config JSON file path.
    """

    return team_dir(team_name) / "config.json"


def inboxes_dir(team_name: str) -> Path:
    """Return team inbox directory path.

    Args:
        team_name: Team identifier.

    Returns:
        Path: Inboxes directory path.
    """

    return team_dir(team_name) / "inboxes"


def inbox_path(team_name: str, agent_name: str) -> Path:
    """Return inbox file path for a team/agent pair.

    Args:
        team_name: Team identifier.
        agent_name: Agent name.

    Returns:
        Path: Inbox JSON file path.
    """

    return inboxes_dir(team_name) / f"{agent_name}.json"


def tasks_base_dir() -> Path:
    """Return base tasks directory.

    Returns:
        Path: `~/.claude/tasks`.
    """

    return claude_dir() / "tasks"


def tasks_dir(team_name: str) -> Path:
    """Return task directory path for a team.

    Args:
        team_name: Team identifier.

    Returns:
        Path: Team task directory path.
    """

    return tasks_base_dir() / team_name


def task_path(team_name: str, task_id: str) -> Path:
    """Return task file path for a team/task id pair.

    Args:
        team_name: Team identifier.
        task_id: Task identifier.

    Returns:
        Path: Task JSON file path.
    """

    return tasks_dir(team_name) / f"{task_id}.json"


@dataclass(slots=True)
class TeamManager:
    """Manage team configuration and member roster persistence.

    Args:
        team_name: Team identifier.
    """

    team_name: str
    session_id: str = field(init=False)

    def __post_init__(self) -> None:
        """Create a unique session id for the lead controller."""

        self.session_id = str(uuid4())

    async def create(
        self,
        description: str | None = None,
        cwd: str | None = None,
    ) -> dict[str, Any]:
        """Create team directory structure and initial config.

        Args:
            description: Optional team description.
            cwd: Optional default working directory for lead member.

        Returns:
            dict[str, Any]: Created config payload.
        """

        team = team_dir(self.team_name)
        team.mkdir(parents=True, exist_ok=True)
        inboxes_dir(self.team_name).mkdir(parents=True, exist_ok=True)
        tasks_dir(self.team_name).mkdir(parents=True, exist_ok=True)

        now_ms = int(time() * 1000)
        lead_name = "controller"
        lead_agent_id = f"{lead_name}@{self.team_name}"
        config: dict[str, Any] = {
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

    async def add_member(self, member: dict[str, Any]) -> None:
        """Add or replace a team member by name.

        Args:
            member: Member payload to insert.
        """

        config = await self.get_config()
        config["members"] = [m for m in config["members"] if m.get("name") != member.get("name")]
        config["members"].append(member)
        self._write_config(config)

    async def remove_member(self, name: str) -> None:
        """Remove a team member by name.

        Args:
            name: Member name.
        """

        config = await self.get_config()
        config["members"] = [m for m in config["members"] if m.get("name") != name]
        self._write_config(config)

    async def get_config(self) -> dict[str, Any]:
        """Load current team config JSON.

        Returns:
            dict[str, Any]: Parsed team config.

        Raises:
            RuntimeError: If config file does not exist.
        """

        path = team_config_path(self.team_name)
        if not path.exists():
            raise RuntimeError(f'Team "{self.team_name}" does not exist (no config.json)')
        return json.loads(path.read_text("utf-8"))

    def exists(self) -> bool:
        """Check whether team config exists on disk.

        Returns:
            bool: `True` when team config file exists.
        """

        return team_config_path(self.team_name).exists()

    async def destroy(self) -> None:
        """Delete team and task directories for this team."""

        tdir = team_dir(self.team_name)
        tasks = tasks_dir(self.team_name)
        if tdir.exists():
            shutil.rmtree(tdir, ignore_errors=True)
        if tasks.exists():
            shutil.rmtree(tasks, ignore_errors=True)

    def _write_config(self, config: dict[str, Any]) -> None:
        """Persist team config payload to disk.

        Args:
            config: Team config payload.
        """

        path = team_config_path(self.team_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2), "utf-8")
