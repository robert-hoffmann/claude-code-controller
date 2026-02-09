"""In-memory mirror of worker state used by API and websocket fan-out."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_MESSAGES_PER_AGENT = 500


@dataclass(slots=True)
class StateMirror:
    """Track session/agent/message state from worker events and snapshots.

    Attributes:
        session: Session status payload.
        agents: Agent map keyed by agent name.
        messages: Message history map keyed by agent name.
        pending_approvals: Approval request map keyed by approval id.
    """

    session: dict[str, Any] = field(
        default_factory=lambda: {"initialized": False, "teamName": ""}
    )
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)
    messages: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    pending_approvals: dict[str, dict[str, Any]] = field(default_factory=dict)

    def clear(self) -> None:
        """Reset mirror to empty/default state."""

        self.session = {"initialized": False, "teamName": ""}
        self.agents.clear()
        self.messages.clear()
        self.pending_approvals.clear()

    def apply_snapshot(self, snapshot: dict[str, Any]) -> None:
        """Replace mirror state from a full worker snapshot.

        Args:
            snapshot: Snapshot payload returned by `state.snapshot`.
        """

        self.session = dict(snapshot.get("session") or {"initialized": False, "teamName": ""})
        self.agents = {
            a["name"]: dict(a) for a in (snapshot.get("agents") or []) if isinstance(a, dict)
        }
        self.messages = {
            k: list(v) for k, v in (snapshot.get("messages") or {}).items() if isinstance(v, list)
        }
        self.pending_approvals = {
            a["id"]: dict(a)
            for a in (snapshot.get("pendingApprovals") or [])
            if isinstance(a, dict) and a.get("id")
        }

    def ws_snapshot(self) -> dict[str, Any]:
        """Build websocket snapshot payload for newly connected clients.

        Returns:
            dict[str, Any]: Snapshot event payload.
        """

        return {
            "type": "snapshot",
            "session": self.session,
            "agents": list(self.agents.values()),
            "messages": self.messages,
            "pendingApprovals": list(self.pending_approvals.values()),
        }

    def handle_worker_event(self, event: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Apply worker event to local state and return outbound websocket events.

        Args:
            event: Worker event name.
            payload: Worker event payload.

        Returns:
            list[dict[str, Any]]: Zero or more websocket event payloads.
        """

        out: list[dict[str, Any]] = []

        if event == "session.initialized":
            self.session = {"initialized": True, "teamName": payload.get("teamName", "")}
            out.append({"type": "session:initialized", "teamName": self.session["teamName"]})
            return out

        if event == "session.shutdown":
            self.clear()
            out.append({"type": "session:shutdown"})
            return out

        if event == "agent.spawned":
            agent = dict(payload.get("agent") or {})
            if agent.get("name"):
                self.agents[agent["name"]] = agent
            out.append({"type": "agent:spawned", "agent": agent})
            return out

        if event == "agent.exited":
            name = payload.get("agent")
            code = payload.get("exitCode")
            if name in self.agents:
                self.agents[name]["status"] = "exited"
                self.agents[name]["exitCode"] = code
            out.append({"type": "agent:exited", "agent": name, "exitCode": code})
            return out

        if event == "agent.idle":
            name = payload.get("agent")
            if name in self.agents and self.agents[name].get("status") != "exited":
                self.agents[name]["status"] = "idle"
            out.append({"type": "agent:idle", "agent": name})
            return out

        if event == "agent.message":
            name = payload.get("agent")
            message = dict(payload.get("message") or {})
            if name:
                bucket = self.messages.setdefault(name, [])
                bucket.append(message)
                if len(bucket) > MAX_MESSAGES_PER_AGENT:
                    del bucket[:-MAX_MESSAGES_PER_AGENT]

                if name in self.agents and not message.get("isSystem"):
                    self.agents[name]["status"] = "running"

            out.append({"type": "agent:message", "agent": name, "message": message})
            return out

        if event == "agent.shutdown_approved":
            out.append({"type": "agent:shutdown_approved", "agent": payload.get("agent")})
            return out

        if event == "approval.plan":
            approval = dict(payload.get("approval") or {})
            approval_id = approval.get("id")
            if approval_id:
                self.pending_approvals[approval_id] = approval
            out.append({"type": "approval:plan", "approval": approval})
            return out

        if event == "approval.permission":
            approval = dict(payload.get("approval") or {})
            approval_id = approval.get("id")
            if approval_id:
                self.pending_approvals[approval_id] = approval
            out.append({"type": "approval:permission", "approval": approval})
            return out

        if event == "error":
            out.append({"type": "error", "message": payload.get("message", "Unknown error")})
            return out

        return out
