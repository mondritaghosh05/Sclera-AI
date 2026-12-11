"""Status, provider matrix, audit log, and event inspection routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter(tags=["status"])


@router.get("/api/status/providers")
@router.get("/api/providers")
async def get_provider_status(request: Request) -> dict:
    """Return active models, fallback state, missing-key status, and usage counters."""
    orchestrator = request.app.state.orchestrator
    return orchestrator.providers.get_status()


@router.get("/api/status/audit")
async def get_audit_log(request: Request, limit: int = 50) -> dict:
    """Return recent user-visible tool audit log entries."""
    orchestrator = request.app.state.orchestrator
    return {"entries": orchestrator.safety.get_audit_log(limit=limit)}


@router.get("/api/status/events")
async def get_recent_events(request: Request, limit: int = 50) -> dict:
    """Return recent events emitted on the core event bus."""
    orchestrator = request.app.state.orchestrator
    return {"events": orchestrator.event_bus.recent_events(limit=limit)}
