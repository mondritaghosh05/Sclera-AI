"""Phase 1 tests for voice pipeline, barge-in, open_website tool, and /ws/voice."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.core.orchestrator import CoreOrchestrator
from backend.main import create_app


@pytest.mark.asyncio
async def test_switch_mode_tool_registered() -> None:
    orch = CoreOrchestrator(settings=Settings(gemini_api_key=""))
    res = await orch.call_tool("switch_mode", {"mode": "assist"})
    assert res["current"] == "assist"


def test_api_health_and_ws_voice_handshake() -> None:
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        with client.websocket_connect("/ws/voice") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "session.ready"
            assert ready["mode"] in ("learn", "assist")

            ws.send_json({"type": "mode.switch", "mode": "assist"})
            mode_evt = ws.receive_json()
            assert mode_evt["type"] == "mode.changed"
            assert mode_evt["current"] == "assist"

            ws.send_json(
                {
                    "type": "transcript.line_edited",
                    "line_id": "line-1",
                    "new_text": "Corrected text",
                }
            )
