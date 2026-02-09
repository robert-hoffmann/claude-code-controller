from python_backend.api.state_mirror import StateMirror


def test_snapshot_round_trip() -> None:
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
