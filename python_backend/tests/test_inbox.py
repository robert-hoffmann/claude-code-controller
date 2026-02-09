"""Inbox file helper tests for unread flow and message parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from python_backend.worker.inbox import parse_message, read_inbox, read_unread, write_inbox

pytestmark = pytest.mark.posix_only


def _use_temp_inbox_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Patch inbox path resolver to isolate file operations in tmp dir."""

    def fake_inbox_path(team_name: str, agent_name: str) -> Path:
        return tmp_path / team_name / f"{agent_name}.json"

    monkeypatch.setattr("python_backend.worker.inbox.inbox_path", fake_inbox_path)


def test_write_then_read_unread_marks_messages_as_read(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Unread reads should return unread entries once and mark them as read."""

    _use_temp_inbox_paths(monkeypatch, tmp_path)
    write_inbox(
        "team-a",
        "agent-1",
        {
            "from": "controller",
            "text": "hello",
            "timestamp": "2026-01-01T00:00:00+00:00",
        },
    )

    unread = read_unread("team-a", "agent-1")
    assert len(unread) == 1
    assert unread[0]["text"] == "hello"
    assert read_unread("team-a", "agent-1") == []

    all_messages = read_inbox("team-a", "agent-1")
    assert len(all_messages) == 1
    assert all_messages[0]["read"] is True


def test_parse_message_reads_structured_json() -> None:
    """Parser should decode structured JSON message text payloads."""

    parsed = parse_message({"text": '{"type":"shutdown_request","requestId":"req-1"}'})
    assert parsed["type"] == "shutdown_request"
    assert parsed["requestId"] == "req-1"


def test_parse_message_returns_plain_text_for_non_json_text() -> None:
    """Parser should return plain-text wrapper for non-JSON strings."""

    parsed = parse_message({"text": "plain-text-message"})
    assert parsed == {"type": "plain_text", "text": "plain-text-message"}


def test_parse_message_handles_non_string_text() -> None:
    """Parser should coerce non-string text values to plain-text representation."""

    parsed = parse_message({"text": 1234})
    assert parsed == {"type": "plain_text", "text": "1234"}
