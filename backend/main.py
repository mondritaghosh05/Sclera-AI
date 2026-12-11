"""FastAPI entry point for ScleraAI backend."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

if os.name == "nt":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.routes_session import router as session_router
from backend.api.routes_status import router as status_router
from backend.api.ws_gateway import router as ws_router
from backend.config import get_settings
from backend.core.orchestrator import CoreOrchestrator

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("sclera.main")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        orchestrator = CoreOrchestrator(settings=get_settings())
        app.state.orchestrator = orchestrator
        await orchestrator.event_bus.publish(
            "system.started",
            {"mode": orchestrator.memory.active_mode},
            source="main",
        )
        logger.info("ScleraAI backend initialized (mode=%s)", orchestrator.memory.active_mode)
        yield
        await orchestrator.shutdown()
        await orchestrator.event_bus.publish("system.stopped", {}, source="main")

    app = FastAPI(
        title="ScleraAI Backend",
        version="0.1.0",
        description="Voice-first AI co-pilot core & modular backend.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(status_router)
    app.include_router(session_router)
    app.include_router(ws_router)

    @app.get("/health")
    @app.get("/api/health")
    async def health_check() -> dict:
        orchestrator: CoreOrchestrator = app.state.orchestrator
        return {
            "status": "ok",
            "service": "sclera-ai",
            "mode": orchestrator.memory.active_mode,
            "voice_brain_active": orchestrator.providers.capabilities["voice_brain"].active,
        }

    # Serve built React frontend (frontend/dist) for same-origin & Cloudflare Tunnel sharing
    frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    assets_dir = frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith(("api/", "ws/")):
            raise HTTPException(status_code=404, detail="Not found")
        index_file = frontend_dist / "index.html"
        if not index_file.is_file():
            raise HTTPException(
                status_code=404,
                detail="Frontend build not found. Run 'npm --prefix frontend run build'.",
            )
        candidate = (frontend_dist / full_path).resolve()
        if full_path and candidate.is_file() and frontend_dist.resolve() in candidate.parents:
            return FileResponse(str(candidate))
        return FileResponse(str(index_file))

    return app


app = create_app()
