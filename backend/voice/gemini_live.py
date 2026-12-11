"""GeminiLiveProvider: bidirectional speech-to-speech via google-genai Live API."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any, AsyncIterator

from google import genai
from google.genai import types

from backend.config import Settings, is_secret_configured
from backend.core.providers import ProviderManager
from backend.voice.providers import VoiceEvent, VoiceProvider

logger = logging.getLogger("sclera.voice.gemini_live")


class GeminiLiveProvider(VoiceProvider):
    """Primary speech-to-speech provider using Gemini Live API (16 kHz in / 24 kHz out)."""

    name = "gemini_live"

    def __init__(self, settings: Settings, provider_manager: ProviderManager) -> None:
        self.settings = settings
        self.provider_manager = provider_manager
        self._client: genai.Client | None = None
        self._session_cm: Any = None
        self._session: Any = None
        self._active_model: str = settings.gemini_live_model
        self._resumption_handle: str | None = None
        self._closed = False
        self._last_user_audio_ts: float | None = None
        self._awaiting_first_audio = False
        self._last_first_audio_ms: float | None = None
        self._last_connect_params: dict[str, Any] | None = None
        self._turn_count = 0
        self._audio_chunks_in = 0
        self._last_audio_log_ts = time.monotonic()

    @property
    def active_model(self) -> str:
        return self._active_model

    def _build_tools(self, tools: list[dict[str, Any]]) -> list[types.Tool]:
        if not tools:
            return []
        declarations: list[types.FunctionDeclaration] = []
        for t in tools:
            params = dict(t.get("parameters") or {"type": "object", "properties": {}})
            # Remove JSON schema metadata keys not accepted by Gemini FunctionDeclaration
            params.pop("$schema", None)
            params.pop("additionalProperties", None)
            declarations.append(
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t.get("description", ""),
                    parameters=params,
                )
            )
        return [types.Tool(function_declarations=declarations)]

    def _build_config(
        self,
        *,
        system_instruction: str,
        tools: list[dict[str, Any]],
        voice_name: str,
    ) -> types.LiveConnectConfig:
        resumption = types.SessionResumptionConfig(
            handle=self._resumption_handle
        )
        compression = types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        )
        speech_cfg = types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=voice_name or self.settings.gemini_voice_name
                )
            )
        )
        return types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            speech_config=speech_cfg,
            system_instruction=types.Content(
                parts=[types.Part.from_text(text=system_instruction)]
            ),
            tools=self._build_tools(tools) or None,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            session_resumption=resumption,
            context_window_compression=compression,
        )

    async def connect(
        self,
        *,
        system_instruction: str,
        tools: list[dict[str, Any]],
        voice_name: str,
    ) -> None:
        if not is_secret_configured(self.settings.gemini_api_key):
            raise RuntimeError("GEMINI_API_KEY is missing or a placeholder.")

        self._closed = False
        self._last_connect_params = {
            "system_instruction": system_instruction,
            "tools": tools,
            "voice_name": voice_name,
        }

        # Verify model availability & fallback chain at startup
        verified = await self.provider_manager.verify_gemini_live_model()
        if verified == "cascaded_local":
            raise RuntimeError("No Gemini Live model available; caller should use CascadedProvider.")
        self._active_model = verified

        self._client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options={"api_version": "v1beta"},
        )
        config = self._build_config(
            system_instruction=system_instruction,
            tools=tools,
            voice_name=voice_name,
        )

        try:
            self._session_cm = self._client.aio.live.connect(
                model=self._active_model,
                config=config,
            )
            self._session = await self._session_cm.__aenter__()
            self.provider_manager.usage.record_request(f"gemini_live:{self._active_model}")
            logger.info("Connected GeminiLiveProvider using model=%s voice=%s", self._active_model, voice_name)
        except Exception as exc:
            # Automatic fallback to GEMINI_LIVE_FALLBACK_MODEL if primary connect fails
            fallback = self.settings.gemini_live_fallback_model
            if self._active_model != fallback:
                logger.warning(
                    "Primary Live model %s failed (%s); falling back to %s",
                    self._active_model,
                    type(exc).__name__,
                    fallback,
                )
                self._active_model = fallback
                cap = self.provider_manager.capabilities["voice_brain"]
                cap.active = fallback
                cap.in_fallback = True
                cap.last_error = type(exc).__name__
                self.provider_manager.usage.record_fallback(self.settings.gemini_live_model)
                await self.provider_manager.event_bus.publish(
                    "provider.fallback",
                    {
                        "capability": "voice_brain",
                        "from": self.settings.gemini_live_model,
                        "to": fallback,
                        "reason": type(exc).__name__,
                    },
                    source="gemini_live",
                )
                self._session_cm = self._client.aio.live.connect(
                    model=fallback,
                    config=config,
                )
                self._session = await self._session_cm.__aenter__()
                self.provider_manager.usage.record_request(f"gemini_live:{fallback}")
            else:
                raise

    async def send_audio(self, pcm16_16k: bytes) -> None:
        if self._session is None or self._closed or not pcm16_16k:
            return
        self._last_user_audio_ts = time.perf_counter()
        self._awaiting_first_audio = True
        self._audio_chunks_in += 1
        now = time.monotonic()
        if now - self._last_audio_log_ts >= 2.0:
            logger.info(
                "Audio flow: %d incoming 16kHz PCM chunks in last %.1fs (turn=%d)",
                self._audio_chunks_in,
                now - self._last_audio_log_ts,
                self._turn_count + 1,
            )
            self._audio_chunks_in = 0
            self._last_audio_log_ts = now
        await self._session.send_realtime_input(
            audio=types.Blob(data=pcm16_16k, mime_type="audio/pcm;rate=16000")
        )

    async def send_text(self, text: str) -> None:
        if self._session is None or self._closed or not text.strip():
            return
        self._last_user_audio_ts = time.perf_counter()
        self._awaiting_first_audio = True
        await self._session.send_client_content(
            turns=types.Content(
                role="user",
                parts=[types.Part.from_text(text=text)],
            ),
            turn_complete=True,
        )

    async def send_tool_response(
        self,
        call_id: str,
        name: str,
        response: dict[str, Any],
    ) -> None:
        if self._session is None or self._closed:
            return
        await self._session.send_tool_response(
            function_responses=[
                types.FunctionResponse(
                    id=call_id,
                    name=name,
                    response=response,
                )
            ]
        )

    async def interrupt(self) -> None:
        # Gemini Live handles audio barge-in via built-in VAD; we can also reset awaiting state.
        self._awaiting_first_audio = False

    async def _reconnect_if_needed(self) -> bool:
        if self._closed or not self._last_connect_params or not self._client:
            return False
        try:
            if self._session_cm is not None:
                with contextlib.suppress(Exception):
                    await self._session_cm.__aexit__(None, None, None)
            config = self._build_config(**self._last_connect_params)
            self._session_cm = self._client.aio.live.connect(
                model=self._active_model,
                config=config,
            )
            self._session = await self._session_cm.__aenter__()
            logger.info("Reconnected Gemini Live session via resumption handle.")
            return True
        except Exception as exc:
            logger.warning("Session resumption reconnect failed: %s", exc)
            return False

    async def receive(self) -> AsyncIterator[VoiceEvent]:
        while not self._closed and self._session is not None:
            turn_finished = False
            try:
                async for response in self._session.receive():
                    if self._closed:
                        return

                    # Session resumption handle update
                    resumption_update = getattr(response, "session_resumption_update", None)
                    if resumption_update:
                        new_handle = getattr(resumption_update, "new_handle", None)
                        if new_handle:
                            self._resumption_handle = new_handle

                    # Tool calls
                    tool_call = getattr(response, "tool_call", None)
                    if tool_call and getattr(tool_call, "function_calls", None):
                        for fc in tool_call.function_calls:
                            yield VoiceEvent(
                                type="tool_call",
                                data={
                                    "id": getattr(fc, "id", "") or "",
                                    "name": fc.name,
                                    "args": dict(fc.args or {}),
                                },
                            )

                    server_content = getattr(response, "server_content", None)
                    if not server_content:
                        continue

                    if getattr(server_content, "interrupted", False):
                        self._awaiting_first_audio = False
                        turn_finished = True
                        logger.info("Gemini Live VAD detected interruption (barge-in) on turn %d", self._turn_count + 1)
                        yield VoiceEvent(type="interrupted")

                    in_tx = getattr(server_content, "input_transcription", None)
                    if in_tx and getattr(in_tx, "text", None):
                        logger.debug("Input transcription: %s", in_tx.text)
                        yield VoiceEvent(
                            type="input_transcript",
                            data={
                                "text": in_tx.text,
                                "final": bool(getattr(in_tx, "finished", False)),
                            },
                        )

                    out_tx = getattr(server_content, "output_transcription", None)
                    if out_tx and getattr(out_tx, "text", None):
                        yield VoiceEvent(
                            type="output_transcript",
                            data={
                                "text": out_tx.text,
                                "final": bool(getattr(out_tx, "finished", False)),
                            },
                        )

                    model_turn = getattr(server_content, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                if self._awaiting_first_audio and self._last_user_audio_ts is not None:
                                    first_audio_ms = round(
                                        (time.perf_counter() - self._last_user_audio_ts) * 1000,
                                        2,
                                    )
                                    self._last_first_audio_ms = first_audio_ms
                                    self._awaiting_first_audio = False
                                    yield VoiceEvent(
                                        type="latency_metric",
                                        data={"first_audio_ms": first_audio_ms},
                                    )
                                yield VoiceEvent(
                                    type="audio_out",
                                    audio_bytes=inline.data,
                                )

                    if getattr(server_content, "turn_complete", False):
                        self._awaiting_first_audio = False
                        turn_finished = True
                        self._turn_count += 1
                        logger.info(
                            "Gemini Live turn %d complete; continuing receive loop for next turn.",
                            self._turn_count,
                        )
                        yield VoiceEvent(type="turn_complete")

                # In google-genai Live SDK, session.receive() returns after each turn_complete.
                # Keep the same live session open for Turn 2+! Only reconnect if stream closed unexpectedly.
                if not self._closed and not turn_finished:
                    logger.info("Gemini Live receive stream ended without turn_complete; attempting resumption.")
                    reconnected = await self._reconnect_if_needed()
                    if not reconnected:
                        break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Gemini Live receive error: %s", exc)
                if not self._closed:
                    reconnected = await self._reconnect_if_needed()
                    if reconnected:
                        continue
                yield VoiceEvent(
                    type="error",
                    data={"message": f"Voice session error: {type(exc).__name__}"},
                )
                break

    async def close(self) -> None:
        self._closed = True
        if self._session_cm is not None:
            with contextlib.suppress(Exception):
                await self._session_cm.__aexit__(None, None, None)
            self._session_cm = None
            self._session = None
