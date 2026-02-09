from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .team_manager import inbox_path


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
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
    return datetime.now(timezone.utc).isoformat()


def _ensure_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("[]", "utf-8")


def write_inbox(
    team_name: str,
    agent_name: str,
    message: dict[str, Any],
) -> None:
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


def read_inbox(team_name: str, agent_name: str) -> list[dict[str, Any]]:
    path = inbox_path(team_name, agent_name)
    if not path.exists():
        return []
    return json.loads(path.read_text("utf-8") or "[]")


def read_unread(team_name: str, agent_name: str) -> list[dict[str, Any]]:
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


def parse_message(msg: dict[str, Any]) -> dict[str, Any]:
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
