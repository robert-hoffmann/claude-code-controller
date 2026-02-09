"""Typed dictionaries for worker/team/inbox protocol payloads."""

from __future__ import annotations

from typing import Any, Literal, TypedDict


class InboxMessage(TypedDict):
    """Serialized inbox message file entry.

    Attributes:
        from_: Sender identifier.
        text: Message payload text.
        timestamp: ISO-8601 timestamp string.
        read: Read flag.
        color: Optional UI color override.
        summary: Optional summary for compact display.
    """

    from_: str
    text: str
    timestamp: str
    read: bool
    color: str | None
    summary: str | None


StructuredType = Literal[
    "task_assignment",
    "task_completed",
    "shutdown_request",
    "shutdown_approved",
    "idle_notification",
    "plan_approval_request",
    "plan_approval_response",
    "permission_request",
    "permission_response",
    "sandbox_permission_request",
    "sandbox_permission_response",
    "plain_text",
]


class StructuredMessage(TypedDict, total=False):
    """Parsed structured message payload fields."""

    type: StructuredType
    text: str
    from_: str
    requestId: str
    timestamp: str
    reason: str
    approved: bool
    feedback: str
    planContent: str
    toolName: str
    description: str
    input: Any
    summary: str
    idleReason: str


TaskStatus = Literal["pending", "in_progress", "completed"]


class TeamMember(TypedDict, total=False):
    """Team-member config entry."""

    agentId: str
    name: str
    agentType: str
    model: str
    prompt: str
    color: str
    planModeRequired: bool
    joinedAt: int
    tmuxPaneId: str
    cwd: str
    subscriptions: list[str]
    backendType: str


class TeamConfig(TypedDict):
    """Team config file structure."""

    name: str
    description: str | None
    createdAt: int
    leadAgentId: str
    leadSessionId: str
    members: list[TeamMember]


class TaskFile(TypedDict, total=False):
    """Task JSON file structure."""

    id: str
    subject: str
    description: str
    activeForm: str
    owner: str
    status: TaskStatus
    blocks: list[str]
    blockedBy: list[str]
    metadata: dict[str, Any]
