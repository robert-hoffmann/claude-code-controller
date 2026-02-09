# Tests Package

This folder contains backend unit-style tests for protocol, API routing, state
projection, and worker behavior.

## Testing Goals

- Validate transport contracts (IPC encoding/decoding and envelopes).
- Verify API route validation and error mapping behavior.
- Verify worker spawn and broadcast edge cases.
- Verify file-backed inbox behavior and structured message parsing.
- Keep regressions localized and easy to debug.

## Test File Map

| Test File                     | Focus Area |
|------------------------------|------------|
| `test_ipc_protocol.py`       | JSON-line protocol encode/decode and envelope shape rules |
| `test_api_routes.py`         | API request validation and HTTP status mapping |
| `test_state_mirror.py`       | Worker event -> WS state projection behavior |
| `test_inbox.py`              | Inbox write/read/read_unread and parser behavior |
| `test_worker_spawn.py`       | Worker spawn permission mapping and rollback in worker state |
| `test_worker_broadcast.py`   | Broadcast robustness during client-set mutation |
| `test_controller_spawn.py`   | Controller member rollback when process spawn fails |
| `test_platform_audit.py`     | Runtime boundary checks for POSIX-only primitives |

## Run Tests

Run all backend tests:

```bash
uv run -m pytest -q python_backend/tests
```

Run Windows-compatible subset only:

```bash
uv run -m pytest -q python_backend/tests -m "not posix_only"
```

Run a focused subset:

```bash
uv run -m pytest -q python_backend/tests/test_worker_spawn.py
uv run -m pytest -q python_backend/tests/test_api_routes.py
```

## Test Conventions

- Prefer small, deterministic tests with explicit setup.
- Use stubs/fakes for process and IPC boundaries.
- Keep assertions on externally observable behavior.
- Add regression tests whenever fixing a bug.
- Mark POSIX-bound tests with `@pytest.mark.posix_only`.

## Adding New Tests

Recommended flow:

1. Reproduce the issue with a failing test first (TDD).
2. Implement minimal code change to make the test pass.
3. Add neighboring assertions if the behavior has edge cases.
4. Run the full `python_backend/tests` suite before merge.
