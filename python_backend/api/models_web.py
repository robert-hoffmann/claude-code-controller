"""Pydantic models for API request/response payload contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class InitSessionBody(BaseModel):
    """Request body for `/api/session/init`."""

    teamName: str | None = None
    cwd: str | None = None
    claudeBinary: str | None = None
    apiKey: str | None = None
    baseUrl: str | None = None
    env: dict[str, str] | None = None


class SpawnAgentBody(BaseModel):
    """Request body for `/api/agents/spawn`."""

    name: str
    type: str | None = None
    model: str | None = None
    cwd: str | None = None
    permissions: str | None = None
    apiKey: str | None = None
    baseUrl: str | None = None
    env: dict[str, str] | None = None


class SendMessageBody(BaseModel):
    """Request body for `/api/agents/{name}/send`."""

    message: str
    summary: str | None = None


class ApproveBody(BaseModel):
    """Request body for `/api/agents/{name}/approve`."""

    requestId: str
    type: Literal["plan", "permission"]
    approve: bool = True
    feedback: str | None = None


class SessionInfo(BaseModel):
    """Session status payload."""

    initialized: bool
    teamName: str


class AgentInfo(BaseModel):
    """Agent status payload."""

    name: str
    type: str
    model: str | None = None
    pid: int | None = None
    status: Literal["running", "idle", "exited"]
    exitCode: int | None = None
    spawnedAt: int


class MessageModel(BaseModel):
    """Agent message payload model."""

    id: str
    from_: str = Field(alias="from")
    text: str
    timestamp: str
    summary: str | None = None
    isSystem: bool | None = None

    model_config = {"populate_by_name": True}


class ApprovalModel(BaseModel):
    """Pending approval payload model."""

    id: str
    agent: str
    type: Literal["plan", "permission"]
    timestamp: str
    planContent: str | None = None
    toolName: str | None = None
    description: str | None = None


class SnapshotModel(BaseModel):
    """WebSocket snapshot payload model."""

    type: Literal["snapshot"] = "snapshot"
    session: SessionInfo
    agents: list[dict[str, Any]]
    messages: dict[str, list[dict[str, Any]]]
    pendingApprovals: list[dict[str, Any]]
