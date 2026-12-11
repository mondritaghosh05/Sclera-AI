"""Phase 0 verification tests for core, config, providers, tools, events, and API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings, is_secret_configured, resolve_user_name
from backend.core.event_bus import EventBus
from backend.core.orchestrator import CoreOrchestrator
from backend.core.safety import SafetyGateError
from backend.main import create_app


def test_secret_placeholder_detection() -> None:
    assert is_secret_configured("") is False
    assert is_secret_configured("   ") is False
    assert is_secret_configured("PASTE_ELEVENLABS_API_KEY_HERE") is False
    assert is_secret_configured("real-key-value") is True


def test_user_name_resolution_priority() -> None:
    # 1. Profile override wins over everything
    assert resolve_user_name("Explicit", profile_override="Aria") == "Aria"
    # 2. Explicit non-Auto .env value wins over OS username
    assert resolve_user_name("Swarnavo", profile_override=None) == "Swarnavo"
    # 3. "Auto" falls back to OS username (never literally "Auto")
    auto_resolved = resolve_user_name("Auto", profile_override=None)
    assert auto_resolved is None or auto_resolved.lower() != "auto"


@pytest.mark.asyncio
async def test_event_bus_pub_sub() -> None:
    bus = EventBus()
    received: list[str] = []

    async def on_evt(event):
        received.append(f"{event.name}:{event.payload.get('msg')}")

    unsub = bus.subscribe("test.ping", on_evt)
    await bus.publish("test.ping", {"msg": "pong"}, source="test")
    unsub()
    await bus.publish("test.ping", {"msg": "ignored"}, source="test")

    assert received == ["test.ping:pong"]


@pytest.mark.asyncio
async def test_orchestrator_hello_tool_and_audit() -> None:
    settings = Settings(
        gemini_api_key="",
        elevenlabs_api_key="PASTE_ELEVENLABS_API_KEY_HERE",
        user_name="TestUser",
    )
    orch = CoreOrchestrator(settings=settings)
    events: list[str] = []
    orch.event_bus.subscribe("tool.executed", lambda e: events.append(e.payload["tool"]))

    result = await orch.call_tool("hello_sclera")
    assert result["greeting"] == "Hello, TestUser! Sclera is ready."
    assert result["resolved_user_name"] == "TestUser"
    assert events == ["hello_sclera"]

    audit = orch.safety.get_audit_log()
    assert len(audit) == 1
    assert audit[0]["tool_name"] == "hello_sclera"
    assert audit[0]["status"] == "executed"

    # Missing Gemini key should fall back cleanly without crashing
    status = orch.providers.get_status()
    assert status["capabilities"]["voice_brain"]["key_status"] == "missing_key"
    assert status["capabilities"]["voice_brain"]["active"] == "cascaded_local"
    # Ensure no secret values leak into status
    assert "PASTE_" not in str(status)


@pytest.mark.asyncio
async def test_safety_kill_switch_blocks_tools() -> None:
    orch = CoreOrchestrator(settings=Settings(gemini_api_key=""))
    orch.safety.trigger_kill_switch("test")
    with pytest.raises(SafetyGateError):
        await orch.call_tool("hello_sclera")
    orch.safety.reset_kill_switch()
    res = await orch.call_tool("hello_sclera", {"name": "Partner"})
    assert res["greeting"] == "Hello, Partner! Sclera is ready."


def test_fastapi_health_status_and_hello_endpoint() -> None:
    app = create_app()
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        providers = client.get("/api/status/providers")
        assert providers.status_code == 200
        assert "capabilities" in providers.json()

        hello = client.post("/api/session/hello", json={"name": "ScleraTester"})
        assert hello.status_code == 200
        body = hello.json()
        assert body["ok"] is True
        assert body["result"]["greeting"] == "Hello, ScleraTester! Sclera is ready."

        mode = client.post("/api/session/mode", json={"mode": "assist"})
        assert mode.status_code == 200
        assert mode.json()["current"] == "assist"
