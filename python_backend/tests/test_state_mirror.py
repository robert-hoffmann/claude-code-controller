"""State mirror tests for snapshot application and event handling."""

from __future__ import annotations

from python_backend.api.state_mirror import MAX_MESSAGES_PER_AGENT, StateMirror


def test_snapshot_round_trip() -> None:
    """Applying a snapshot should produce equivalent websocket snapshot shape."""

    mirror = StateMirror()
    snapshot = {
        "session": {"initialized": True, "teamName": "team-a"},
        "agents": [
            {
                "name": "a1",
                "type": "general-purpose",
                "status": "running",
                "spawnedAt": 1,
            }
        ],
        "messages": {"a1": [{"id": "m1", "from": "a1", "text": "hi", "timestamp": "t"}]},
        "pendingApprovals": [{"id": "r1", "agent": "a1", "type": "plan", "timestamp": "t"}],
    }
    mirror.apply_snapshot(snapshot)

    ws_snapshot = mirror.ws_snapshot()
    assert ws_snapshot["type"] == "snapshot"
    assert ws_snapshot["session"]["teamName"] == "team-a"
    assert len(ws_snapshot["agents"]) == 1
    assert len(ws_snapshot["messages"]["a1"]) == 1
    assert len(ws_snapshot["pendingApprovals"]) == 1


def test_event_mapping_updates_state() -> None:
    """Known events should update local mirror state and emit mapped events."""

    mirror = StateMirror()

    events = mirror.handle_worker_event("session.initialized", {"teamName": "t1"})
    assert events[0]["type"] == "session:initialized"
    assert mirror.session["initialized"] is True

    events = mirror.handle_worker_event(
        "agent.spawned",
        {
            "agent": {
                "name": "a1",
                "type": "general-purpose",
                "status": "running",
                "spawnedAt": 1,
            }
        },
    )
    assert events[0]["type"] == "agent:spawned"
    assert mirror.agents["a1"]["status"] == "running"


def test_agent_message_event_enforces_message_cap() -> None:
    """Message retention should enforce per-agent maximum history size."""

    mirror = StateMirror()
    for index in range(MAX_MESSAGES_PER_AGENT + 7):
        mirror.handle_worker_event(
            "agent.message",
            {
                "agent": "a1",
                "message": {
                    "id": f"m-{index}",
                    "from": "a1",
                    "text": f"msg-{index}",
                    "timestamp": "t",
                },
            },
        )

    assert len(mirror.messages["a1"]) == MAX_MESSAGES_PER_AGENT
    assert mirror.messages["a1"][0]["id"] == "m-7"


def test_unknown_event_is_ignored() -> None:
    """Unknown events should produce no outbound websocket messages."""

    mirror = StateMirror()
    assert mirror.handle_worker_event("unknown.event", {"x": 1}) == []
