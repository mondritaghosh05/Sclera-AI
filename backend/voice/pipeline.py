"""VoicePipeline bridging client WebSocket <-> active VoiceProvider + CoreOrchestrator."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any, Callable, Awaitable

from backend.core.orchestrator import CoreOrchestrator
from backend.voice.barge_in import BargeInController
from backend.voice.cascaded import CascadedProvider
from backend.voice.gemini_live import GeminiLiveProvider
from backend.voice.providers import VoiceEvent, VoiceProvider

logger = logging.getLogger("sclera.voice.pipeline")

SendJsonFn = Callable[[dict[str, Any]], Awaitable[None]]
SendBytesFn = Callable[[bytes], Awaitable[None]]


class VoicePipeline:
    """Manages one user voice session, provider fallback, tool calls, and barge-in."""

    def __init__(
        self,
        orchestrator: CoreOrchestrator,
        send_json: SendJsonFn,
        send_bytes: SendBytesFn,
        is_remote: bool = False,
    ) -> None:
        self.orchestrator = orchestrator
        self.send_json = send_json
        self.send_bytes = send_bytes
        self.is_remote = is_remote
        self.barge_in = BargeInController(orchestrator.event_bus, orchestrator.safety)
        self.provider: VoiceProvider | None = None
        self._recv_task: asyncio.Task | None = None
        self._active_tool_tasks: set[asyncio.Task] = set()
        self._running = False
        self._transcript_history: dict[str, str] = {}

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        mode = self.orchestrator.memory.active_mode
        system_prompt = self.orchestrator.get_system_prompt()
        if self.is_remote:
            tools = [
                t.to_declaration()
                for t in self.orchestrator.tool_registry.list_tools(mode=mode)
                if t.module_id != "computer_control"
            ]
        else:
            tools = self.orchestrator.tool_registry.declarations(mode=mode)
        voice_name = self.orchestrator.settings.gemini_voice_name

        await self.send_json({"type": "state.changed", "state": "thinking"})

        primary = GeminiLiveProvider(
            settings=self.orchestrator.settings,
            provider_manager=self.orchestrator.providers,
        )
        try:
            await primary.connect(
                system_instruction=system_prompt,
                tools=tools,
                voice_name=voice_name,
            )
            self.provider = primary
        except Exception as exc:
            logger.warning("Falling back to CascadedProvider: %s", exc)
            fallback = CascadedProvider(self.orchestrator.settings)
            await fallback.connect(
                system_instruction=system_prompt,
                tools=tools,
                voice_name=voice_name,
            )
            self.provider = fallback
            await self.send_json(
                {
                    "type": "provider.fallback",
                    "from": self.orchestrator.settings.gemini_live_model,
                    "to": "cascaded_local",
                    "reason": type(exc).__name__,
                }
            )

        await self.send_json(
            {
                "type": "provider.status",
                "status": self.orchestrator.providers.get_status(),
            }
        )
        await self.send_json({"type": "state.changed", "state": "listening"})
        self._recv_task = asyncio.create_task(self._receive_loop())

    async def _receive_loop(self) -> None:
        assert self.provider is not None
        try:
            async for event in self.provider.receive():
                if not self._running:
                    break
                await self._dispatch_voice_event(event)
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Unhandled error in voice receive loop")
        finally:
            if self._running:
                await self.send_json({"type": "state.changed", "state": "idle"})

    async def _dispatch_voice_event(self, event: VoiceEvent) -> None:
        if event.type == "audio_out" and event.audio_bytes:
            await self.send_json({"type": "state.changed", "state": "speaking"})
            await self.send_bytes(event.audio_bytes)
            return

        if event.type == "input_transcript":
            await self.send_json(
                {
                    "type": "transcript.input",
                    "text": event.data.get("text", ""),
                    "final": event.data.get("final", False),
                }
            )
            return

        if event.type == "output_transcript":
            await self.send_json(
                {
                    "type": "transcript.output",
                    "text": event.data.get("text", ""),
                    "final": event.data.get("final", False),
                }
            )
            return

        if event.type == "interrupted":
            self.barge_in.mark_detected()
            info = await self.barge_in.handle_interruption(
                reason="vad_barge_in",
                cancel_actions=False,
            )
            await self.send_json({"type": "voice.interrupted", **info})
            await self.send_json({"type": "state.changed", "state": "listening"})
            return

        if event.type == "turn_complete":
            await self.send_json({"type": "turn.complete"})
            await self.send_json({"type": "state.changed", "state": "listening"})
            return

        if event.type == "latency_metric":
            await self.send_json({"type": "latency.metric", **event.data})
            return

        if event.type == "state_changed":
            await self.send_json({"type": "state.changed", **event.data})
            return

        if event.type == "tool_call":
            name = event.data.get("name", "")
            is_non_blocking = False
            try:
                is_non_blocking = self.orchestrator.tool_registry.get(name).non_blocking
            except Exception:
                pass
            if is_non_blocking:
                task = asyncio.create_task(self._handle_tool_call(event.data))
                self._active_tool_tasks.add(task)
                task.add_done_callback(self._active_tool_tasks.discard)
            else:
                await self._handle_tool_call(event.data)
            return

        if event.type == "error":
            await self.send_json({"type": "error", **event.data})

    async def _handle_tool_call(self, data: dict[str, Any]) -> None:
        call_id = data.get("id", "")
        name = data.get("name", "")
        args = data.get("args", {})
        await self.send_json({"type": "state.changed", "state": "acting"})
        await self.send_json({"type": "tool.status", "tool": name, "status": "running", "args": args})

        try:
            result = await self.orchestrator.call_tool(
                name, args, is_remote=self.is_remote, source="voice.tool"
            )
            # Keep Live tool response compact: omit raw screenshot base64 blob from JSON response
            if isinstance(result, dict) and "screenshot" in result:
                compact = {k: v for k, v in result.items() if k != "screenshot"}
            else:
                compact = result
            response_payload = {"ok": True, "result": compact}
            await self.send_json(
                {"type": "tool.status", "tool": name, "status": "completed", "result": compact}
            )
        except asyncio.CancelledError:
            response_payload = {"ok": False, "error": "Cancelled by user"}
            await self.send_json(
                {"type": "tool.status", "tool": name, "status": "cancelled"}
            )
        except Exception as exc:
            response_payload = {"ok": False, "error": str(exc)}
            await self.send_json(
                {"type": "tool.status", "tool": name, "status": "failed", "error": str(exc)}
            )

        if self.provider:
            await self.provider.send_tool_response(call_id, name, response_payload)

    async def send_audio(self, pcm16_16k: bytes) -> None:
        if self.provider and self._running:
            await self.provider.send_audio(pcm16_16k)

    async def send_text(self, text: str) -> None:
        if self.provider and self._running:
            await self.provider.send_text(text)

    async def handle_line_edited(self, line_id: str, new_text: str) -> None:
        self._transcript_history[line_id] = new_text
        self.orchestrator.memory.working.set(
            f"transcript:{line_id}", new_text, ttl_seconds=3600
        )
        await self.orchestrator.event_bus.publish(
            "transcript.line_edited",
            {"line_id": line_id, "new_text": new_text},
            source="ws_gateway",
        )
        if self.provider and self._running and new_text.strip():
            await self.provider.send_text(
                f"[User corrected previous transcript line {line_id} to]: {new_text}"
            )

    async def cancel_active_tools(self) -> None:
        for task in list(self._active_tool_tasks):
            if not task.done():
                task.cancel()
        self._active_tool_tasks.clear()

    async def trigger_barge_in(self, cancel_actions: bool = False) -> None:
        self.barge_in.mark_detected()
        if cancel_actions:
            await self.cancel_active_tools()
        if self.provider:
            await self.provider.interrupt()
        info = await self.barge_in.handle_interruption(
            reason="client_barge_in",
            cancel_actions=cancel_actions,
        )
        await self.send_json({"type": "voice.interrupted", **info})

    async def stop(self) -> None:
        self._running = False
        await self.cancel_active_tools()
        if self._recv_task is not None:
            self._recv_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recv_task
            self._recv_task = None
        if self.provider is not None:
            await self.provider.close()
            self.provider = None
        await self.send_json({"type": "state.changed", "state": "idle"})
