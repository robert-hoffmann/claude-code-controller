# Python Backend POC

This folder contains the FastAPI + worker split backend prototype.
It uses `uv` and an isolated `.venv`.

## Install

```bash
uv venv .venv
uv sync --all-extras
```

## Run worker and API separately

```bash
uv run -m python_backend.worker.main
uv run -m python_backend.api.main
```

Default endpoints:

- API: `http://127.0.0.1:3456/api/*`
- WebSocket: `ws://127.0.0.1:3456/ws`
- IPC socket: `/tmp/ccc_worker.sock`

## Run both (dev helper)

```bash
uv run -m python_backend.run_dev
```

## Run tests

```bash
uv run -m pytest -q python_backend/tests
```
