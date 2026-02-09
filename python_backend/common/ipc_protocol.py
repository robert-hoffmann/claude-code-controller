"""Shared JSON-line IPC protocol helpers for worker and API services."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import uuid4


class IpcProtocolError(Exception):
    """Raised when IPC messages are malformed."""


@dataclass(slots=True)
class IpcResponse:
    """Structured IPC response model used by callers.

    Attributes:
        request_id: Request correlation id.
        ok: Command success flag.
        result: Optional command result payload.
        error: Optional command error string.
    """

    request_id: str
    ok: bool
    result: dict[str, Any] | None = None
    error: str | None = None


def new_request_id() -> str:
    """Generate a unique request id for IPC command messages.

    Returns:
        str: UUID4 request id.
    """

    return str(uuid4())


def encode_message(payload: dict[str, Any]) -> bytes:
    """Encode IPC payload as UTF-8 JSON line.

    Args:
        payload: JSON-serializable payload.

    Returns:
        bytes: Newline-terminated encoded payload.
    """

    return (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")


def decode_message(raw_line: bytes) -> dict[str, Any]:
    """Decode one UTF-8 JSON-line IPC message.

    Args:
        raw_line: Raw newline-terminated bytes.

    Returns:
        dict[str, Any]: Decoded object payload.

    Raises:
        IpcProtocolError: If data is empty, not UTF-8, not JSON, or not object.
    """

    try:
        decoded = raw_line.decode("utf-8").strip()
        if not decoded:
            raise IpcProtocolError("Empty IPC line")
        data = json.loads(decoded)
    except UnicodeDecodeError as exc:
        raise IpcProtocolError("IPC line is not valid UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise IpcProtocolError("IPC line is not valid JSON") from exc

    if not isinstance(data, dict):
        raise IpcProtocolError("IPC payload must be a JSON object")
    return data


def make_event(event: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build standard event envelope used by worker event stream.

    Args:
        event: Event name.
        payload: Event payload object.

    Returns:
        dict[str, Any]: Event envelope.
    """

    return {"event": event, "payload": payload}


def make_response(
    request_id: str,
    ok: bool,
    *,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Build standard command response envelope.

    Args:
        request_id: Request correlation id.
        ok: Success flag.
        result: Optional success payload.
        error: Optional error string.

    Returns:
        dict[str, Any]: Response envelope.
    """

    base: dict[str, Any] = {"id": request_id, "ok": ok}
    if ok:
        base["result"] = result or {}
    else:
        base["error"] = error or "Unknown IPC error"
    return base
