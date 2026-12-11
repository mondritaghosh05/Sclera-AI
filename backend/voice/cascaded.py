"""CascadedProvider fallback when Gemini Live is unavailable or quota-limited."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, AsyncIterator

from backend.config import Settings, is_secret_configured
from backend.voice.providers import VoiceEvent, VoiceProvider

logger = logging.getLogger("sclera.voice.cascaded")


class CascadedProvider(VoiceProvider):
    """Last-resort fallback provider (text/STT -> Gemini text -> local TTS/captions)."""

    name = "cascaded_local"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._queue: asyncio.Queue[VoiceEvent | None] = asyncio.Queue()
        self._closed = False
        self._system_instruction = ""

    async def connect(
        self,
        *,
        system_instruction: str,
        tools: list[dict[str, Any]],
        voice_name: str,
    ) -> None:
        self._system_instruction = system_instruction
        self._closed = False
        await self._queue.put(
            VoiceEvent(
                type="output_transcript",
                data={
                    "text": "Gemini Live is unavailable right now; running in cascaded fallback mode.",
                    "final": True,
                },
            )
        )

    async def send_audio(self, pcm16_16k: bytes) -> None:
        # In cascaded mode without local faster-whisper model downloaded,
        # audio frames are safely ignored until text/STT input arrives.
        _ = pcm16_16k

    async def send_text(self, text: str) -> None:
        if self._closed or not text.strip():
            return
        await self._queue.put(VoiceEvent(type="state_changed", data={"state": "thinking"}))

        reply = "I'm in local fallback mode. Please check your Gemini API key or quota."
        if is_secret_configured(self.settings.gemini_api_key):
            try:
                from google import genai  # type: ignore

                client = genai.Client(api_key=self.settings.gemini_api_key)
                resp = await asyncio.to_thread(
                    client.models.generate_content,
                    model="gemini-2.5-flash",
                    contents=text,
                )
                if getattr(resp, "text", None):
                    reply = resp.text.strip()
            except Exception as exc:
                logger.warning("Cascaded Gemini text call failed: %s", exc)

        await self._queue.put(
            VoiceEvent(type="output_transcript", data={"text": reply, "final": True})
        )
        await self._queue.put(VoiceEvent(type="turn_complete"))
        await self._queue.put(VoiceEvent(type="state_changed", data={"state": "listening"}))

    async def send_tool_response(
        self, call_id: str, name: str, response: dict[str, Any]
    ) -> None:
        _ = (call_id, name, response)

    async def interrupt(self) -> None:
        await self._queue.put(VoiceEvent(type="interrupted"))

    async def receive(self) -> AsyncIterator[VoiceEvent]:
        while not self._closed:
            item = await self._queue.get()
            if item is None:
                break
            yield item

    async def close(self) -> None:
        self._closed = True
        await self._queue.put(None)
