"""Session, mode switching, user name resolution, and Phase 0 hello tool routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/session", tags=["session"])


class HelloRequest(BaseModel):
    name: str | None = None


class ModeSwitchRequest(BaseModel):
    mode: Literal["learn", "assist"]


class UserNameRequest(BaseModel):
    name: str | None = None


@router.get("/info")
async def get_session_info(request: Request) -> dict:
    """Return resolved user name, active mode, and registered tool declarations."""
    orchestrator = request.app.state.orchestrator
    mode = orchestrator.memory.active_mode
    return {
        "user_name": orchestrator.get_user_name(),
        "mode": mode,
        "tools": orchestrator.tool_registry.declarations(mode=mode),
    }


@router.post("/hello")
async def run_hello_tool(request: Request, body: HelloRequest | None = None) -> dict:
    """Execute the Phase 0 hello_sclera tool end-to-end via the orchestrator."""
    orchestrator = request.app.state.orchestrator
    args = {"name": body.name} if body and body.name is not None else {}
    result = await orchestrator.call_tool("hello_sclera", args, source="api.session")
    return {"ok": True, "result": result}


@router.post("/mode")
async def switch_mode(request: Request, body: ModeSwitchRequest) -> dict:
    """Switch between Student Mode ('learn') and Professional Mode ('assist')."""
    orchestrator = request.app.state.orchestrator
    return await orchestrator.set_mode(body.mode, source="api.session")


@router.post("/user-name")
async def set_user_name(request: Request, body: UserNameRequest) -> dict:
    """Set or clear the profile memory user name override ('Call me <name>')."""
    orchestrator = request.app.state.orchestrator
    orchestrator.memory.set_profile_name_override(body.name)
    return {"user_name": orchestrator.get_user_name()}
