"""Asynchronous pub/sub event bus for decoupled module communication."""

from __future__ import annotations

import asyncio
import inspect
import logging
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

logger = logging.getLogger("sclera.event_bus")

EventHandler = Callable[["Event"], Any | Awaitable[Any]]


@dataclass(slots=True, frozen=True)
class Event:
    """Immutable event emitted through the ScleraAI event bus."""

    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    source: str = "core"
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def to_dict(self) -> dict[str, Any]:
        """Serialize event to a JSON-safe dictionary."""
        return {
            "name": self.name,
            "payload": self.payload,
            "source": self.source,
            "timestamp": self.timestamp,
            "trace_id": self.trace_id,
        }


class EventBus:
    """In-process async event bus supporting exact and wildcard ('*') subscriptions."""

    def __init__(self, history_limit: int = 200) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._history: deque[Event] = deque(maxlen=history_limit)
        self._lock = asyncio.Lock()

    def subscribe(self, event_name: str, handler: EventHandler) -> Callable[[], None]:
        """Register a handler for an event name (or '*' for all events). Returns unsubscribe fn."""
        self._subscribers[event_name].append(handler)

        def unsubscribe() -> None:
            handlers = self._subscribers.get(event_name)
            if handlers and handler in handlers:
                handlers.remove(handler)

        return unsubscribe

    async def publish(
        self,
        name: str,
        payload: dict[str, Any] | None = None,
        source: str = "core",
        trace_id: str | None = None,
    ) -> Event:
        """Publish an event to all matching subscribers."""
        event = Event(
            name=name,
            payload=payload or {},
            source=source,
            trace_id=trace_id or uuid.uuid4().hex[:12],
        )
        async with self._lock:
            self._history.append(event)

        handlers = list(self._subscribers.get(name, [])) + list(
            self._subscribers.get("*", [])
        )
        if not handlers:
            return event

        for handler in handlers:
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                logger.exception(
                    "Error in event handler %s for event %s",
                    getattr(handler, "__name__", repr(handler)),
                    name,
                )
        return event

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent events as dictionaries (most recent last)."""
        items = list(self._history)[-limit:]
        return [e.to_dict() for e in items]
