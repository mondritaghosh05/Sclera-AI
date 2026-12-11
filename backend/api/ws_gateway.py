"""WebSocket gateway bridging frontend audio/events with VoicePipeline."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.safety import is_remote_host
from backend.voice.pipeline import VoicePipeline

logger = logging.getLogger("sclera.ws_gateway")

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket) -> None:
    """Bidirectional WebSocket for live PCM audio and Sclera state/transcript events."""
    await websocket.accept()
    orchestrator = websocket.app.state.orchestrator

    async def send_json(payload: dict[str, Any]) -> None:
        try:
            await websocket.send_text(json.dumps(payload))
        except (WebSocketDisconnect, RuntimeError):
            pass

    async def send_bytes(data: bytes) -> None:
        try:
            await websocket.send_bytes(data)
        except (WebSocketDisconnect, RuntimeError):
            pass

    host_hdr = websocket.headers.get("x-forwarded-host") or websocket.headers.get("host")
    remote_session = is_remote_host(host_hdr)
    if remote_session:
        logger.info("Remote tunnel session detected (host=%s); computer_control tools disabled.", host_hdr)

    pipeline = VoicePipeline(
        orchestrator=orchestrator,
        send_json=send_json,
        send_bytes=send_bytes,
        is_remote=remote_session,
    )

    # Forward mode.changed and computer.* events from orchestrator to client
    async def on_mode_changed(event: Any) -> None:
        await send_json({"type": "mode.changed", **event.payload})

    async def on_computer_event(event: Any) -> None:
        await send_json({"type": event.name, **event.payload})

    unsub_mode = orchestrator.event_bus.subscribe("mode.changed", on_mode_changed)
    unsub_comp_action = orchestrator.event_bus.subscribe("computer.action", on_computer_event)
    unsub_comp_confirm = orchestrator.event_bus.subscribe(
        "computer.confirmation_required", on_computer_event
    )
    unsub_comp_resolved = orchestrator.event_bus.subscribe(
        "computer.confirmation_resolved", on_computer_event
    )

    try:
        # Send initial state snapshot
        await send_json(
            {
                "type": "session.ready",
                "user_name": orchestrator.get_user_name(),
                "mode": orchestrator.memory.active_mode,
                "provider_status": orchestrator.providers.get_status(),
            }
        )

        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break

            raw_bytes = message.get("bytes")
            if raw_bytes is not None:
                await pipeline.send_audio(raw_bytes)
                continue

            raw_text = message.get("text")
            if raw_text is None:
                continue

            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError:
                await send_json({"type": "error", "message": "Invalid JSON message"})
                continue

            msg_type = data.get("type")
            if msg_type == "session.start":
                await pipeline.start()
            elif msg_type == "session.stop":
                await pipeline.stop()
            elif msg_type == "mode.switch":
                mode = data.get("mode")
                if mode in ("learn", "assist"):
                    await orchestrator.set_mode(mode, source="ws_gateway")
            elif msg_type == "transcript.line_edited":
                line_id = str(data.get("line_id", ""))
                new_text = str(data.get("new_text", ""))
                await pipeline.handle_line_edited(line_id, new_text)
            elif msg_type == "barge_in":
                await pipeline.trigger_barge_in(
                    cancel_actions=bool(data.get("cancel_actions", False))
                )
            elif msg_type == "text.input":
                await pipeline.send_text(str(data.get("text", "")))
            elif msg_type == "computer.confirm_response":
                cid = data.get("confirmation_id")
                approved = bool(data.get("approved", False))
                await orchestrator.computer_control.agent_loop.resolve_confirmation(
                    confirmation_id=str(cid) if cid else None,
                    approved=approved,
                )
            elif msg_type == "computer.kill_switch":
                if data.get("reset"):
                    orchestrator.safety.reset_kill_switch()
                    await send_json({"type": "computer.kill_switch", "active": False})
                else:
                    orchestrator.safety.trigger_kill_switch("ui_stop_button")
                    await pipeline.cancel_active_tools()
                    await send_json({"type": "computer.kill_switch", "active": True})
    except WebSocketDisconnect:
        logger.info("Voice WebSocket disconnected.")
    finally:
        unsub_mode()
        unsub_comp_action()
        unsub_comp_confirm()
        unsub_comp_resolved()
        await pipeline.stop()
