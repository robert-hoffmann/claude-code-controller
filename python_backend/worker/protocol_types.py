from __future__ import annotations

from typing import Any, Literal, TypedDict


class InboxMessage(TypedDict):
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
    name: str
    description: str | None
    createdAt: int
    leadAgentId: str
    leadSessionId: str
    members: list[TeamMember]


class TaskFile(TypedDict, total=False):
    id: str
    subject: str
    description: str
    activeForm: str
    owner: str
    status: TaskStatus
    blocks: list[str]
    blockedBy: list[str]
    metadata: dict[str, Any]
