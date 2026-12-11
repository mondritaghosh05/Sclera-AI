"""Barge-in coordinator and latency tracker for <300 ms interruption target."""

from __future__ import annotations

import time
from typing import Any

from backend.core.event_bus import EventBus
from backend.core.safety import SafetyManager


class BargeInController:
    """Coordinates immediate playback flush, kill-switch on stop, and latency logging."""

    def __init__(self, event_bus: EventBus, safety: SafetyManager) -> None:
        self.event_bus = event_bus
        self.safety = safety
        self._last_barge_in_start: float | None = None
        self.last_barge_in_ms: float | None = None

    def mark_detected(self) -> None:
        self._last_barge_in_start = time.perf_counter()

    async def handle_interruption(
        self,
        *,
        reason: str = "user_speech",
        cancel_actions: bool = False,
        source: str = "voice.barge_in",
    ) -> dict[str, Any]:
        """Emit voice.interrupted and optionally trigger the computer-control kill switch."""
        elapsed_ms: float | None = None
        if self._last_barge_in_start is not None:
            elapsed_ms = round((time.perf_counter() - self._last_barge_in_start) * 1000, 2)
            self.last_barge_in_ms = elapsed_ms
            self._last_barge_in_start = None

        if cancel_actions:
            self.safety.trigger_kill_switch(reason=f"barge_in:{reason}")

        payload: dict[str, Any] = {
            "reason": reason,
            "cancel_actions": cancel_actions,
            "barge_in_ms": elapsed_ms,
        }
        await self.event_bus.publish("voice.interrupted", payload, source=source)
        return payload
