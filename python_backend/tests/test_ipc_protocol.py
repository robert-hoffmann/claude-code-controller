"""IPC protocol tests for encode/decode and envelope helpers."""

from __future__ import annotations

import pytest

from python_backend.common.ipc_protocol import (
    IpcProtocolError,
    decode_message,
    encode_message,
    make_event,
    make_response,
)


def test_encode_decode_round_trip() -> None:
    """Encoded payloads should decode back to the original object."""

    payload = {"id": "1", "cmd": "health.ping", "payload": {"x": 1}}
    encoded = encode_message(payload)
    decoded = decode_message(encoded)
    assert decoded == payload


def test_decode_rejects_invalid_json() -> None:
    """Decoder should reject invalid JSON lines."""

    with pytest.raises(IpcProtocolError, match="JSON"):
        decode_message(b"not-json\n")


def test_decode_rejects_empty_line() -> None:
    """Decoder should reject empty lines."""

    with pytest.raises(IpcProtocolError, match="Empty"):
        decode_message(b"\n")


def test_decode_rejects_invalid_utf8() -> None:
    """Decoder should reject invalid UTF-8 input bytes."""

    with pytest.raises(IpcProtocolError, match="UTF-8"):
        decode_message(b"\xff\n")


def test_decode_rejects_non_object_json() -> None:
    """Decoder should reject JSON values that are not objects."""

    with pytest.raises(IpcProtocolError, match="JSON object"):
        decode_message(b"[]\n")


def test_make_event_builds_standard_shape() -> None:
    """Event builder should create standard event envelope fields."""

    assert make_event("agent.spawned", {"agent": "a1"}) == {
        "event": "agent.spawned",
        "payload": {"agent": "a1"},
    }


def test_make_response_builds_success_and_error_shapes() -> None:
    """Response builder should produce standard success and error envelopes."""

    assert make_response("req-1", True, result={"ok": 1}) == {
        "id": "req-1",
        "ok": True,
        "result": {"ok": 1},
    }
    assert make_response("req-2", False) == {
        "id": "req-2",
        "ok": False,
        "error": "Unknown IPC error",
    }
