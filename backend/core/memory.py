"""Working memory (in-memory with TTL) and namespaced MemoryAPI for modules."""

from __future__ import annotations

import time
from typing import Any, Literal

ModeName = Literal["learn", "assist"]


class WorkingMemory:
    """In-memory session/working memory store with optional per-key TTL."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[float | None, Any]] = {}

    def get(self, key: str, default: Any = None) -> Any:
        entry = self._data.get(key)
        if entry is None:
            return default
        expires_at, value = entry
        if expires_at is not None and time.monotonic() > expires_at:
            self._data.pop(key, None)
            return default
        return value

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        expires_at = (
            time.monotonic() + ttl_seconds if ttl_seconds is not None else None
        )
        self._data[key] = (expires_at, value)

    def delete(self, key: str) -> None:
        self._data.pop(key, None)


class NamespacedMemory:
    """Isolated key-value view over WorkingMemory for a single module."""

    def __init__(self, namespace: str, store: WorkingMemory) -> None:
        self._prefix = f"{namespace}:"
        self._store = store

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(self._prefix + key, default)

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        self._store.set(self._prefix + key, value, ttl_seconds=ttl_seconds)

    def delete(self, key: str) -> None:
        self._store.delete(self._prefix + key)


class MemoryManager:
    """Core memory coordinator managing working memory and profile overrides."""

    def __init__(self) -> None:
        self.working = WorkingMemory()
        self._profile_name_override: str | None = None
        self._active_mode: ModeName = "learn"

    def for_module(self, module_id: str) -> NamespacedMemory:
        return NamespacedMemory(module_id, self.working)

    @property
    def profile_name_override(self) -> str | None:
        return self._profile_name_override

    def set_profile_name_override(self, name: str | None) -> None:
        self._profile_name_override = name.strip() if name and name.strip() else None

    @property
    def active_mode(self) -> ModeName:
        return self._active_mode

    def set_active_mode(self, mode: ModeName) -> None:
        self._active_mode = mode
