"""VoiceProvider interface and normalized voice session events."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Literal

VoiceEventType = Literal[
    "audio_out",
    "input_transcript",
    "output_transcript",
    "interrupted",
    "turn_complete",
    "tool_call",
    "state_changed",
    "provider_fallback",
    "latency_metric",
    "error",
]


@dataclass(slots=True)
class VoiceEvent:
    """Normalized event yielded by any VoiceProvider implementation."""

    type: VoiceEventType
    data: dict[str, Any] = field(default_factory=dict)
    audio_bytes: bytes | None = None


class VoiceProvider(ABC):
    """Abstract interface for speech-to-speech or cascaded voice providers."""

    name: str = "base"

    @abstractmethod
    async def connect(
        self,
        *,
        system_instruction: str,
        tools: list[dict[str, Any]],
        voice_name: str,
    ) -> None:
        """Open a live or streaming session."""

    @abstractmethod
    async def send_audio(self, pcm16_16k: bytes) -> None:
        """Send a chunk of 16-bit 16 kHz mono PCM microphone audio."""

    @abstractmethod
    async def send_text(self, text: str) -> None:
        """Send a text turn or correction into the active session."""

    @abstractmethod
    async def send_tool_response(
        self,
        call_id: str,
        name: str,
        response: dict[str, Any],
    ) -> None:
        """Return a tool execution result back to the model."""

    @abstractmethod
    async def interrupt(self) -> None:
        """Signal an explicit barge-in / interruption."""

    @abstractmethod
    async def receive(self) -> AsyncIterator[VoiceEvent]:
        """Yield normalized VoiceEvent items from the provider."""
        yield VoiceEvent(type="turn_complete")  # pragma: no cover

    @abstractmethod
    async def close(self) -> None:
        """Close the session and release resources."""
