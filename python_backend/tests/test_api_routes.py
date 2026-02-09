from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from python_backend.api.routes import create_api_router
from python_backend.api.state_mirror import StateMirror


@dataclass
class FakeIpc:
    responses: dict[str, dict[str, Any]] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def send_command(self, cmd: str, payload: dict[str, Any], timeout: float = 15.0):
        _ = timeout
        self.calls.append((cmd, payload))
        if cmd in self.responses:
            return self.responses[cmd]
        return {"ok": True}


@dataclass
class BackendStub:
    ipc: FakeIpc
    mirror: StateMirror = field(default_factory=StateMirror)


def make_client(ipc: FakeIpc) -> TestClient:
    app = FastAPI()
    app.include_router(create_api_router())
    app.state.backend_service = BackendStub(ipc=ipc)
    return TestClient(app)


def test_spawn_missing_name_returns_400() -> None:
    client = make_client(FakeIpc())
    res = client.post("/api/agents/spawn", json={})
    assert res.status_code == 400
    assert "name" in res.json()["error"]


def test_send_missing_message_returns_400() -> None:
    client = make_client(FakeIpc())
    res = client.post("/api/agents/a1/send", json={})
    assert res.status_code == 400
    assert "message" in res.json()["error"]


def test_session_status_passthrough() -> None:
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
