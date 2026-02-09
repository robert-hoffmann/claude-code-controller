"""HTTP API routes that proxy commands to the worker IPC service."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

# ============================================================================
# Third-Party Packages
# ============================================================================
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse


def iso_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format.

    Returns:
        str: UTC timestamp with timezone offset.
    """

    return datetime.now(timezone.utc).isoformat()


def create_api_router() -> APIRouter:
    """Build API router with session and agent endpoints.

    Returns:
        APIRouter: Configured router mounted at `/api`.
    """

    api = APIRouter(prefix="/api")

    def service(request: Request) -> Any:
        """Read backend service container from FastAPI app state.

        Args:
            request: FastAPI request object.

        Returns:
            Any: Backend service object holding IPC and state mirror members.
        """

        return request.app.state.backend_service

    # ============================================================================
    # Session Endpoints
    # ============================================================================
    @api.post("/session/init")
    async def session_init(request: Request) -> JSONResponse:
        """Initialize worker session.

        Args:
            request: FastAPI request.

        Returns:
            JSONResponse: Worker response or error payload.
        """

        svc = service(request)
        body = await _read_json(request)
        try:
            result = await svc.ipc.send_command("session.init", body)
            return JSONResponse(result)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/session/shutdown")
    async def session_shutdown(request: Request) -> JSONResponse:
        """Shutdown worker session and clear backend state.

        Args:
            request: FastAPI request.

        Returns:
            JSONResponse: Acknowledgement or error payload.
        """

        svc = service(request)
        try:
            await svc.ipc.send_command("session.shutdown", {})
            return JSONResponse({"ok": True})
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.get("/session/status")
    async def session_status(request: Request) -> JSONResponse:
        """Read current session status from worker.

        Args:
            request: FastAPI request.

        Returns:
            JSONResponse: Session status payload or error payload.
        """

        svc = service(request)
        try:
            status = await svc.ipc.send_command("session.status", {})
            return JSONResponse(status)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    # ============================================================================
    # Agent Endpoints
    # ============================================================================
    @api.post("/agents/spawn")
    async def agent_spawn(request: Request) -> JSONResponse:
        """Spawn a new agent.

        Args:
            request: FastAPI request.

        Returns:
            JSONResponse: Spawn response or validation/error payload.
        """

        svc = service(request)
        body = await _read_json(request)
        if not body.get("name"):
            return JSONResponse({"error": "name is required"}, status_code=400)
        try:
            result = await svc.ipc.send_command("agent.spawn", body)
            return JSONResponse(result)
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/{name}/send")
    async def agent_send(name: str, request: Request) -> JSONResponse:
        """Send user text input to an agent.

        Args:
            name: Agent name from URL path.
            request: FastAPI request.

        Returns:
            JSONResponse: Acknowledgement or validation/error payload.
        """

        svc = service(request)
        body = await _read_json(request)
        if not body.get("message"):
            return JSONResponse({"error": "message is required"}, status_code=400)
        try:
            await svc.ipc.send_command(
                "agent.send",
                {
                    "agent": name,
                    "message": body["message"],
                    "summary": body.get("summary"),
                    "messageId": str(uuid4()),
                    "timestamp": iso_now(),
                },
            )
            return JSONResponse({"ok": True})
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/{name}/kill")
    async def agent_kill(name: str, request: Request) -> JSONResponse:
        """Force-kill an agent process.

        Args:
            name: Agent name from URL path.
            request: FastAPI request.

        Returns:
            JSONResponse: Acknowledgement or error payload.
        """

        svc = service(request)
        _ = request
        try:
            await svc.ipc.send_command("agent.kill", {"agent": name})
            return JSONResponse({"ok": True})
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/{name}/shutdown")
    async def agent_shutdown(name: str, request: Request) -> JSONResponse:
        """Request graceful shutdown for an agent.

        Args:
            name: Agent name from URL path.
            request: FastAPI request.

        Returns:
            JSONResponse: Acknowledgement or error payload.
        """

        svc = service(request)
        _ = request
        try:
            await svc.ipc.send_command("agent.shutdown", {"agent": name})
            return JSONResponse({"ok": True})
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/{name}/approve")
    async def agent_approve(name: str, request: Request) -> JSONResponse:
        """Send plan/permission approval response for an agent request.

        Args:
            name: Agent name from URL path.
            request: FastAPI request.

        Returns:
            JSONResponse: Acknowledgement or validation/error payload.
        """

        svc = service(request)
        body = await _read_json(request)
        if not body.get("requestId"):
            return JSONResponse({"error": "requestId is required"}, status_code=400)
        if body.get("type") not in {"plan", "permission"}:
            return JSONResponse({"error": 'type must be "plan" or "permission"'}, status_code=400)

        try:
            await svc.ipc.send_command(
                "agent.approve",
                {
                    "agent": name,
                    "requestId": body["requestId"],
                    "type": body["type"],
                    "approve": body.get("approve", True),
                    "feedback": body.get("feedback"),
                },
            )
            svc.mirror.pending_approvals.pop(body["requestId"], None)
            return JSONResponse({"ok": True})
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    return api


async def _read_json(request: Request) -> dict[str, Any]:
    """Safely decode request body as a JSON object.

    Args:
        request: FastAPI request.

    Returns:
        dict[str, Any]: Parsed request body or empty dict for invalid/non-object payloads.
    """

    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}
