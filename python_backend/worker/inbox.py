"""Inbox file helpers for teammate message transport.

This module implements simple JSON-file inbox operations with a file lock to
avoid read/write races between worker/controller/agents.
"""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

# ============================================================================
# Project-Specific
# ============================================================================
from .team_manager import inbox_path

MessagePayload = dict[str, Any]


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive lock for inbox file operations.

    Args:
        path: Target inbox file path.

    Yields:
        None: Context manager lock scope.
    """

    import fcntl

    lock_path = path.with_suffix(path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def iso_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format.

    Returns:
        str: UTC timestamp with timezone offset.
    """

    return datetime.now(timezone.utc).isoformat()


def _ensure_file(path: Path) -> None:
    """Ensure inbox file exists and contains a JSON array.

    Args:
        path: Inbox file path.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("[]", "utf-8")


def write_inbox(
    team_name: str,
    agent_name: str,
    message: MessagePayload,
) -> None:
    """Append a new message entry to an agent inbox.

    Args:
        team_name: Team identifier.
        agent_name: Target agent inbox name.
        message: Message payload fields.
    """

    path = inbox_path(team_name, agent_name)
    _ensure_file(path)

    with file_lock(path):
        messages = json.loads(path.read_text("utf-8") or "[]")
        payload = {
            "from": message.get("from", "controller"),
            "text": message.get("text", ""),
            "timestamp": message.get("timestamp", iso_now()),
            "summary": message.get("summary"),
            "color": message.get("color"),
            "read": False,
        }
        messages.append(payload)
        path.write_text(json.dumps(messages, indent=2), "utf-8")


def read_inbox(team_name: str, agent_name: str) -> list[MessagePayload]:
    """Read all inbox messages for an agent.

    Args:
        team_name: Team identifier.
        agent_name: Agent inbox name.

    Returns:
        list[dict[str, Any]]: Full inbox content.
    """

    path = inbox_path(team_name, agent_name)
    if not path.exists():
        return []
    return json.loads(path.read_text("utf-8") or "[]")


def read_unread(team_name: str, agent_name: str) -> list[MessagePayload]:
    """Read unread messages and mark all inbox entries as read.

    Args:
        team_name: Team identifier.
        agent_name: Agent inbox name.

    Returns:
        list[dict[str, Any]]: Unread messages captured before marking as read.
    """

    path = inbox_path(team_name, agent_name)
    if not path.exists():
        return []

    _ensure_file(path)
    with file_lock(path):
        messages = json.loads(path.read_text("utf-8") or "[]")
        unread = [m for m in messages if not m.get("read")]
        if not unread:
            return []
        for msg in messages:
            msg["read"] = True
        path.write_text(json.dumps(messages, indent=2), "utf-8")
        return unread


def parse_message(msg: MessagePayload) -> MessagePayload:
    """Parse structured JSON message text, with plain-text fallback.

    Args:
        msg: Inbox message entry.

    Returns:
        dict[str, Any]: Structured payload or plain-text wrapper.
    """

    text = msg.get("text", "")
    if not isinstance(text, str):
        return {"type": "plain_text", "text": str(text)}

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and "type" in parsed:
            return parsed
    except json.JSONDecodeError:
        pass

    return {"type": "plain_text", "text": text}
