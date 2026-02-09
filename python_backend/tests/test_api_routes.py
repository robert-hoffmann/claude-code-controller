"""API route tests for input validation and error mapping."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from python_backend.api.routes import create_api_router
from python_backend.api.state_mirror import StateMirror


@dataclass
class FakeIpc:
    """Minimal IPC test double with configurable responses and failures."""

    responses: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: dict[str, Exception] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def send_command(self, cmd: str, payload: dict[str, Any], timeout: float = 15.0):
        """Capture command calls and return configured response/error."""

        _ = timeout
        self.calls.append((cmd, payload))
        if cmd in self.errors:
            raise self.errors[cmd]
        if cmd in self.responses:
            return self.responses[cmd]
        return {"ok": True}


@dataclass
class BackendStub:
    """Container matching route dependency expectations."""

    ipc: FakeIpc
    mirror: StateMirror = field(default_factory=StateMirror)


def make_client(ipc: FakeIpc) -> TestClient:
    """Build a test client with injected IPC/mirror backend stub."""

    app = FastAPI()
    app.include_router(create_api_router())
    app.state.backend_service = BackendStub(ipc=ipc)
    return TestClient(app)


def test_spawn_missing_name_returns_400() -> None:
    """Spawn endpoint should validate required `name`."""

    client = make_client(FakeIpc())
    res = client.post("/api/agents/spawn", json={})
    assert res.status_code == 400
    assert "name" in res.json()["error"]


def test_send_missing_message_returns_400() -> None:
    """Send endpoint should validate required `message`."""

    client = make_client(FakeIpc())
    res = client.post("/api/agents/a1/send", json={})
    assert res.status_code == 400
    assert "message" in res.json()["error"]


def test_session_status_passthrough() -> None:
    """Session status endpoint should proxy worker payload unchanged."""

    ipc = FakeIpc(
        responses={
            "session.status": {
                "initialized": True,
                "teamName": "abc",
                "agents": [],
            }
        }
    )
    client = make_client(ipc)
    res = client.get("/api/session/status")
    assert res.status_code == 200
    assert res.json()["teamName"] == "abc"


def test_approve_missing_request_id_returns_400() -> None:
    """Approve endpoint should require request id."""

    client = make_client(FakeIpc())
    res = client.post("/api/agents/a1/approve", json={"type": "plan"})
    assert res.status_code == 400
    assert "requestId" in res.json()["error"]


def test_approve_invalid_type_returns_400() -> None:
    """Approve endpoint should reject unsupported approval types."""

    client = make_client(FakeIpc())
    res = client.post(
        "/api/agents/a1/approve",
        json={"requestId": "req-1", "type": "invalid"},
    )
    assert res.status_code == 400
    assert 'type must be "plan" or "permission"' in res.json()["error"]


def test_spawn_runtime_error_returns_400() -> None:
    """Route should map runtime worker errors to HTTP 400."""

    ipc = FakeIpc(errors={"agent.spawn": RuntimeError("bad request")})
    client = make_client(ipc)
    res = client.post("/api/agents/spawn", json={"name": "a1"})
    assert res.status_code == 400
    assert "bad request" in res.json()["error"]


def test_spawn_generic_error_returns_503() -> None:
    """Route should map non-runtime errors to HTTP 503."""

    ipc = FakeIpc(errors={"agent.spawn": ValueError("unavailable")})
    client = make_client(ipc)
    res = client.post("/api/agents/spawn", json={"name": "a1"})
    assert res.status_code == 503
    assert "unavailable" in res.json()["error"]


def test_approve_runtime_error_returns_400() -> None:
    """Approve endpoint should map runtime worker errors to HTTP 400."""

    ipc = FakeIpc(errors={"agent.approve": RuntimeError("invalid")})
    client = make_client(ipc)
    res = client.post(
        "/api/agents/a1/approve",
        json={"requestId": "req-2", "type": "plan", "approve": True},
    )
    assert res.status_code == 400
    assert "invalid" in res.json()["error"]


def test_approve_generic_error_returns_503() -> None:
    """Approve endpoint should map non-runtime errors to HTTP 503."""

    ipc = FakeIpc(errors={"agent.approve": ValueError("worker down")})
    client = make_client(ipc)
    res = client.post(
        "/api/agents/a1/approve",
        json={"requestId": "req-3", "type": "permission", "approve": False},
    )
    assert res.status_code == 503
    assert "worker down" in res.json()["error"]
