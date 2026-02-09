from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import uuid4


class IpcProtocolError(Exception):
    """Raised when IPC messages are malformed."""


@dataclass(slots=True)
class IpcResponse:
    request_id: str
    ok: bool
    result: dict[str, Any] | None = None
    error: str | None = None


def new_request_id() -> str:
    return str(uuid4())


def encode_message(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")


def decode_message(raw_line: bytes) -> dict[str, Any]:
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
    return {"event": event, "payload": payload}


def make_response(
    request_id: str,
    ok: bool,
    *,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    base: dict[str, Any] = {"id": request_id, "ok": ok}
    if ok:
        base["result"] = result or {}
    else:
        base["error"] = error or "Unknown IPC error"
    return base
