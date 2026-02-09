from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_api_router() -> APIRouter:
    api = APIRouter(prefix="/api")

    def service(request: Request):
        return request.app.state.backend_service

    @api.post("/session/init")
    async def session_init(request: Request):
        svc = service(request)
        body = await _read_json(request)
        try:
            result = await svc.ipc.send_command("session.init", body)
            return JSONResponse(result)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/session/shutdown")
    async def session_shutdown(request: Request):
        svc = service(request)
        try:
            await svc.ipc.send_command("session.shutdown", {})
            return JSONResponse({"ok": True})
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.get("/session/status")
    async def session_status(request: Request):
        svc = service(request)
        try:
            status = await svc.ipc.send_command("session.status", {})
            return JSONResponse(status)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/spawn")
    async def agent_spawn(request: Request):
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
    async def agent_send(name: str, request: Request):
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
    async def agent_kill(name: str, request: Request):
        svc = service(request)
        try:
            await svc.ipc.send_command("agent.kill", {"agent": name})
            return JSONResponse({"ok": True})
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/{name}/shutdown")
    async def agent_shutdown(name: str, request: Request):
        svc = service(request)
        try:
            await svc.ipc.send_command("agent.shutdown", {"agent": name})
            return JSONResponse({"ok": True})
        except RuntimeError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        except Exception as err:
            return JSONResponse({"error": str(err)}, status_code=503)

    @api.post("/agents/{name}/approve")
    async def agent_approve(name: str, request: Request):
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


async def _read_json(request: Request) -> dict:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}
