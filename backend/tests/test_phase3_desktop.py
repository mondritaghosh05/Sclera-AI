"""Phase 3 tests for Windows app discovery, desktop UIA safety, file operations, and blocklist."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from backend.config import Settings
from backend.core.orchestrator import CoreOrchestrator
from backend.modules.computer_control.actions.app_launcher import discover_windows_app
from backend.modules.computer_control.actions.shell import (
    resolve_user_path,
    validate_safe_path,
)
from backend.modules.computer_control.safety import (
    classify_desktop_safety,
    classify_file_safety,
    is_blocked_financial_app,
)


def test_financial_and_credential_blocklist() -> None:
    for app in ("PhonePe", "Google Pay", "GPay", "Paytm", "BHIM", "Credential Manager", "Bitwarden"):
        blocked, reason = is_blocked_financial_app(app)
        assert blocked is True
        assert "MANUAL_ONLY" in reason

    blocked_ok, _ = is_blocked_financial_app("Spotify")
    assert blocked_ok is False


def test_desktop_safety_tiers() -> None:
    t1, _ = classify_desktop_safety(tool_name="desktop_click", window_title="WhatsApp", target_name="Send")
    assert t1 == "voice_confirm"

    t2, _ = classify_desktop_safety(tool_name="desktop_type", window_title="Discord", target_name="Message #general", press_enter=False)
    assert t2 == "auto"

    t2_send, _ = classify_desktop_safety(tool_name="desktop_send_message", window_title="WhatsApp", target_name="Mom: 'Hi'")
    assert t2_send == "voice_confirm"

    t3, _ = classify_desktop_safety(tool_name="desktop_type", window_title="WhatsApp", target_name="Search", press_enter=True)
    assert t3 == "auto"

    t4, _ = classify_desktop_safety(tool_name="desktop_type", window_title="App", target_name="Password", is_password=True)
    assert t4 == "manual_only"


def test_file_safety_and_system_blocks() -> None:
    with pytest.raises(PermissionError):
        validate_safe_path(Path("C:/Windows/System32/drivers/etc/hosts"))
    with pytest.raises(PermissionError):
        validate_safe_path(Path("C:/Program Files/test.txt"))
    with pytest.raises(PermissionError):
        validate_safe_path(Path("backend/.env"))

    t_copy, _ = classify_file_safety(operation="copy", source="a.txt", destination="b.txt", destination_exists=False)
    assert t_copy == "auto"

    t_overwrite, _ = classify_file_safety(operation="copy", source="a.txt", destination="b.txt", destination_exists=True)
    assert t_overwrite == "voice_confirm"

    t_move, _ = classify_file_safety(operation="move_or_rename", source="a.txt", destination="b.txt")
    assert t_move == "voice_confirm"


def test_app_discovery_windows_and_fallback() -> None:
    notepad = discover_windows_app("notepad")
    assert notepad["installed"] is True
    assert notepad["launch_target"] is not None

    # A known web-only service should not be installed locally and should provide web_url fallback
    yt = discover_windows_app("youtube")
    assert yt["web_url"] == "https://www.youtube.com"


@pytest.mark.asyncio
async def test_phase3_tools_file_and_blocklist_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    (tmp_path / "Documents").mkdir(parents=True, exist_ok=True)
    orch = CoreOrchestrator(settings=Settings(gemini_api_key=""))

    # 1. Financial app blocked via app_open
    blocked_res = await orch.call_tool("app_open", {"app_name": "PhonePe"})
    assert blocked_res["status"] == "manual_only"

    # 2. Create folder in Documents and copy a file into it
    folder_name = f"_sclera_test_{uuid.uuid4().hex[:8]}"
    folder_path = resolve_user_path(f"Documents/{folder_name}")
    src_file = folder_path / "sample.txt"

    res_mk = await orch.call_tool("file_create_folder", {"path": f"Documents/{folder_name}"})
    assert Path(res_mk["created"]).exists()
    src_file.write_text("hello sclera phase 3", encoding="utf-8")

    await orch.call_tool("file_create_folder", {"path": f"Documents/{folder_name}/sub"})
    res_cp = await orch.call_tool(
        "file_copy",
        {
            "source": f"Documents/{folder_name}/sample.txt",
            "destination": f"Documents/{folder_name}/sub",
        },
    )
    assert Path(res_cp["copied_to"]).read_text(encoding="utf-8") == "hello sclera phase 3"

    # 3. Overwrite copy requires VOICE_CONFIRM
    res_overwrite = await orch.call_tool(
        "file_copy",
        {
            "source": f"Documents/{folder_name}/sample.txt",
            "destination": f"Documents/{folder_name}/sub/sample.txt",
        },
    )
    assert res_overwrite["status"] == "awaiting_confirmation"
    assert res_overwrite["verified"] is False

    # 4. read_document on txt + last_opened_file_path memory
    res_read = await orch.call_tool(
        "read_document",
        {"file_path": f"Documents/{folder_name}/sample.txt", "search_query": "phase 3"},
    )
    assert res_read["verified"] is True
    assert "hello sclera phase 3" in res_read["text"]
    assert len(res_read["search_matches"]) == 1

    # Calling read_document without file_path reuses last_opened_file_path
    res_read_last = await orch.call_tool("read_document", {})
    assert res_read_last["verified"] is True
    assert "hello sclera phase 3" in res_read_last["text"]


@pytest.mark.asyncio
async def test_remote_tunnel_blocks_computer_control_and_serves_spa() -> None:
    from fastapi.testclient import TestClient
    from backend.core.safety import SafetyGateError, is_remote_host
    from backend.main import create_app

    assert is_remote_host("vivid-sky-1234.trycloudflare.com") is True
    assert is_remote_host("127.0.0.1:8000") is False
    assert is_remote_host("localhost:5173") is False

    orch = CoreOrchestrator(settings=Settings(gemini_api_key=""))
    # Voice/core tools remain allowed remotely
    hello = await orch.call_tool("hello_sclera", is_remote=True)
    assert "Sclera is ready" in hello["greeting"]

    # computer_control tools are blocked remotely
    with pytest.raises(SafetyGateError):
        await orch.call_tool("browser_navigate", {"url": "https://example.com"}, is_remote=True)

    app = create_app()
    with TestClient(app) as client:
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "ScleraAI" in root_resp.text
