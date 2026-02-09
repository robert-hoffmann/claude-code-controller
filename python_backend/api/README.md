# API Package

This package is the HTTP/WebSocket gateway for the Python backend.
It converts web requests into worker IPC commands and mirrors worker state to
connected UI clients.

## Responsibilities

- Expose REST endpoints under `/api/*` for session and agent actions.
- Maintain a resilient IPC client connection to the worker Unix socket.
- Keep an in-memory mirror of worker state for fast reads and WS snapshots.
- Broadcast worker-driven events to active WebSocket clients.

## High-Level Flow

1. `main.py` starts FastAPI and creates `BackendService`.
2. `IpcClient` connects to the worker socket (`CCC_SOCKET_PATH`).
3. Worker events are applied to `StateMirror`.
4. Resulting WS events are broadcast through `WsHub`.
5. HTTP endpoints proxy commands through `IpcClient.send_command(...)`.

## File Map

| File              | Purpose |
|-------------------|---------|
| `main.py`         | FastAPI app startup/shutdown, WS endpoint, snapshot sync loop |
| `routes.py`       | REST routes and HTTP error mapping |
| `ipc_client.py`   | Async Unix-socket RPC/event client with reconnect logic |
| `state_mirror.py` | In-memory session/agent/message/approval mirror |
| `ws_hub.py`       | WebSocket registry and broadcast helpers |
| `models_web.py`   | Pydantic models for request/response contracts |

## Endpoint to Worker Command Mapping

| HTTP Route                     | Worker Command      |
|--------------------------------|---------------------|
| `POST /api/session/init`       | `session.init`      |
| `POST /api/session/shutdown`   | `session.shutdown`  |
| `GET /api/session/status`      | `session.status`    |
| `POST /api/agents/spawn`       | `agent.spawn`       |
| `POST /api/agents/{name}/send` | `agent.send`        |
| `POST /api/agents/{name}/kill` | `agent.kill`        |
| `POST /api/agents/{name}/shutdown` | `agent.shutdown` |
| `POST /api/agents/{name}/approve`  | `agent.approve`  |

## Error Semantics

- Validation errors in routes return `400`.
- Worker `RuntimeError` values map to `400` (invalid user action/request).
- Other failures map to `503` (worker unavailable/transient issue).

## WebSocket Contract

- Path: `/ws`
- On connect: client receives a full `"type": "snapshot"` payload.
- After connect: client receives incremental event payloads from worker activity.

Common outbound event types include:
- `session:initialized`
- `session:shutdown`
- `agent:spawned`
- `agent:message`
- `agent:idle`
- `agent:exited`
- `approval:plan`
- `approval:permission`
- `error`

## Local Development

Run API only:

```bash
uv run -m python_backend.api.main
```

Run tests focused on API package:

```bash
uv run -m pytest -q python_backend/tests/test_api_routes.py python_backend/tests/test_state_mirror.py
```

## Extension Guide

When adding a new capability:

1. Add/extend worker command handling first.
2. Add a route in `routes.py` that validates payload and maps errors.
3. If state must be visible via WS, update `state_mirror.py`.
4. Add focused tests in `python_backend/tests`.

Keep separation of concerns clear:
- Routes validate/shape transport payloads.
- IPC client handles transport reliability.
- State mirror owns in-memory projection logic.
