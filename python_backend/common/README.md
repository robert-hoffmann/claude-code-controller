# Common Package

This package holds shared, low-level contracts used by both the API service
and the worker service.

## Responsibilities

- Define the JSON-line IPC encoding/decoding helpers.
- Define response/event envelope builders.
- Provide environment-driven runtime settings.

## File Map

| File              | Purpose |
|-------------------|---------|
| `ipc_protocol.py` | IPC message serialization/parsing and envelope helpers |
| `settings.py`     | Runtime configuration loaded from environment variables |

## IPC Protocol (`ipc_protocol.py`)

The worker/API boundary uses newline-delimited JSON over a Unix socket.

Core helpers:
- `encode_message(payload)` -> `bytes`
- `decode_message(raw_line)` -> `dict[str, Any]`
- `make_event(event, payload)` -> standard event envelope
- `make_response(id, ok, ...)` -> standard command response envelope
- `new_request_id()` -> UUID request id generator

### Envelope Shapes

Command request:

```json
{"id":"<request-id>","cmd":"agent.spawn","payload":{"name":"a1"}}
```

Command success response:

```json
{"id":"<request-id>","ok":true,"result":{}}
```

Command error response:

```json
{"id":"<request-id>","ok":false,"error":"..."}
```

Event message:

```json
{"event":"agent.message","payload":{"agent":"a1","message":{}}}
```

## Settings (`settings.py`)

`Settings` is a dataclass with process-wide defaults.

| Environment Variable            | Default                | Description |
|---------------------------------|------------------------|-------------|
| `CCC_SOCKET_PATH`               | `/tmp/ccc_worker.sock` | Worker IPC Unix socket path (POSIX runtime path) |
| `CCC_API_HOST`                  | `127.0.0.1`            | FastAPI bind host |
| `CCC_API_PORT`                  | `3456`                 | FastAPI bind port |
| `CCC_LOG_LEVEL`                 | `INFO`                 | Log level for API/worker |
| `CCC_RECONNECT_DELAY_SECONDS`   | `1.0`                  | IPC reconnect delay |

## Design Notes

- Keep this package dependency-light and transport-focused.
- Avoid app-level business logic here.
- Maintain explicit platform boundaries for transport primitives.
- Any shape change in protocol helpers should be reflected in:
  - API IPC client handling
  - Worker command/event handling
  - Tests under `python_backend/tests/test_ipc_protocol.py`
