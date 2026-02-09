# Worker Package

This package is the backend core. It owns controller lifecycle, agent process
supervision, team/inbox/task persistence, and IPC command/event handling.

## Responsibilities

- Start a Unix-socket IPC server for API clients.
- Translate IPC commands into controller operations.
- Mirror runtime state (session, agents, messages, approvals).
- Broadcast worker events to all connected IPC clients.
- Manage Claude teammate processes and team filesystem artifacts.

## Package Layout

| File                 | Purpose |
|----------------------|---------|
| `main.py`            | Worker service entrypoint, IPC server, command routing |
| `controller.py`      | In-process orchestration for team/session and agent actions |
| `process_manager.py` | Spawn/watch/kill subprocesses (`pexpect`) |
| `inbox.py`           | Inbox file read/write/parse helpers with file locking |
| `inbox_poller.py`    | Poll loop that converts unread inbox messages into events |
| `team_manager.py`    | Team config and filesystem layout helpers |
| `task_manager.py`    | Task-file CRUD and polling helpers |
| `protocol_types.py`  | TypedDict definitions for protocol payloads |

## Runtime Architecture

1. `WorkerService.start()` binds the Unix socket.
2. API clients connect and send JSON-line commands.
3. `_dispatch()` routes each command to a `_cmd_*` handler.
4. Handlers call `ClaudeCodeController` methods.
5. Controller emits domain events (message, idle, approvals, exits).
6. Worker mirrors state and broadcasts normalized event payloads.

## Worker Command Surface

| Command            | Description |
|--------------------|-------------|
| `session.init`     | Initialize controller session and team context |
| `session.shutdown` | Shutdown controller and clear mirrored state |
| `session.status`   | Return session + agent state summary |
| `agent.spawn`      | Spawn agent process and register metadata |
| `agent.send`       | Deliver user message to agent inbox |
| `agent.kill`       | Force terminate an agent |
| `agent.shutdown`   | Send graceful shutdown request message |
| `agent.approve`    | Respond to plan/permission approval requests |
| `state.snapshot`   | Return full mirrored state |
| `health.ping`      | Health probe command |

## Mirrored State Model

`WorkerService` keeps:

- `session`: `{initialized, teamName}`
- `agents`: map by agent name
- `messages`: map `agent -> list[message]` (capped per agent)
- `pending_approvals`: map by approval request id

This mirror is the source for `state.snapshot` and event payloads consumed by
the API state mirror.

## Filesystem Artifacts

By default, runtime files live under `~/.claude`:

- Teams: `~/.claude/teams/<team_name>/config.json`
- Inboxes: `~/.claude/teams/<team_name>/inboxes/*.json`
- Tasks: `~/.claude/tasks/<team_name>/*.json`

## Key Reliability Behaviors

- Client broadcasts iterate over a snapshot list to avoid set-mutation races.
- Agent spawn now rolls back team membership if process spawn fails.
- Inbox polling is resilient: polling errors are swallowed in-loop to keep
  background processing alive.
- Pending IPC requests are failed on disconnect in the API IPC client.

## Local Development

Run worker only:

```bash
uv run -m python_backend.worker.main
```

Focused worker tests:

```bash
uv run -m pytest -q \
  python_backend/tests/test_worker_spawn.py \
  python_backend/tests/test_worker_broadcast.py \
  python_backend/tests/test_controller_spawn.py \
  python_backend/tests/test_inbox.py
```

## Extension Guide

For a new worker command:

1. Add branch in `_dispatch()` in `main.py`.
2. Implement `_cmd_<name>()` with explicit validation and runtime errors.
3. Update state mirror fields if the command changes observable state.
4. Emit broadcast events for UI-facing updates.
5. Add or extend tests in `python_backend/tests`.

For new controller event types:

1. Emit from controller (`controller.py`).
2. Wire handler in `WorkerService._wire_controller_events(...)`.
3. Update API `StateMirror` event mapping when needed.
