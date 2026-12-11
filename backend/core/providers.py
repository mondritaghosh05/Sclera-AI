"""Provider interfaces, free-tier fallbacks, quota counters, and TTL caching."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, TypeVar

from backend.config import Settings, is_secret_configured
from backend.core.event_bus import EventBus

logger = logging.getLogger("sclera.providers")

T = TypeVar("T")


@dataclass(slots=True)
class ProviderCapabilityStatus:
    """Status snapshot for a single capability in the provider matrix."""

    capability: str
    primary: str
    active: str
    fallback_chain: list[str]
    key_status: str  # "configured" | "missing_key" | "local"
    in_fallback: bool = False
    last_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "primary": self.primary,
            "active": self.active,
            "fallback_chain": self.fallback_chain,
            "key_status": self.key_status,
            "in_fallback": self.in_fallback,
            "last_error": self.last_error,
        }


class TTLCache:
    """Simple in-memory TTL cache for provider responses."""

    def __init__(self, default_ttl_seconds: int = 300) -> None:
        self._default_ttl = default_ttl_seconds
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        ttl = self._default_ttl if ttl_seconds is None else ttl_seconds
        self._store[key] = (time.monotonic() + ttl, value)


class UsageTracker:
    """Per-provider usage and error counters."""

    def __init__(self) -> None:
        self.requests: dict[str, int] = defaultdict(int)
        self.failures: dict[str, int] = defaultdict(int)
        self.fallbacks: dict[str, int] = defaultdict(int)
        self.tokens_or_chars: dict[str, int] = defaultdict(int)

    def record_request(self, provider: str, units: int = 0) -> None:
        self.requests[provider] += 1
        if units:
            self.tokens_or_chars[provider] += units

    def record_failure(self, provider: str) -> None:
        self.failures[provider] += 1

    def record_fallback(self, provider: str) -> None:
        self.fallbacks[provider] += 1

    def snapshot(self) -> dict[str, dict[str, int]]:
        providers = (
            set(self.requests)
            | set(self.failures)
            | set(self.fallbacks)
            | set(self.tokens_or_chars)
        )
        return {
            p: {
                "requests": self.requests[p],
                "failures": self.failures[p],
                "fallbacks": self.fallbacks[p],
                "units": self.tokens_or_chars[p],
            }
            for p in sorted(providers)
        }


async def retry_with_backoff(
    fn: Callable[[], Awaitable[T]],
    *,
    retries: int = 2,
    base_delay: float = 0.4,
) -> T:
    """Execute an async call with exponential backoff."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return await fn()
        except Exception as exc:
            last_exc = exc
            if attempt >= retries:
                break
            await asyncio.sleep(base_delay * (2**attempt))
    assert last_exc is not None
    raise last_exc


class ProviderManager:
    """Manages free-tier provider selection, fallbacks, caching, and status reporting."""

    def __init__(self, settings: Settings, event_bus: EventBus) -> None:
        self.settings = settings
        self.event_bus = event_bus
        self.cache = TTLCache(default_ttl_seconds=300)
        self.usage = UsageTracker()
        self.capabilities: dict[str, ProviderCapabilityStatus] = {}
        self._init_matrix()

    def _init_matrix(self) -> None:
        keys = self.settings.provider_key_status()

        voice_active = (
            self.settings.gemini_live_model if keys["gemini"] else "cascaded_local"
        )
        self.capabilities["voice_brain"] = ProviderCapabilityStatus(
            capability="voice_brain",
            primary=self.settings.gemini_live_model,
            active=voice_active,
            fallback_chain=[
                self.settings.gemini_live_model,
                self.settings.gemini_live_fallback_model,
                "cascaded_local",
            ],
            key_status="configured" if keys["gemini"] else "missing_key",
            in_fallback=not keys["gemini"],
            last_error=None if keys["gemini"] else "GEMINI_API_KEY missing or placeholder",
        )

        self.capabilities["optional_voice"] = ProviderCapabilityStatus(
            capability="optional_voice",
            primary="elevenlabs_hybrid",
            active="elevenlabs_hybrid"
            if (self.settings.voice_mode == "elevenlabs_hybrid" and keys["elevenlabs"])
            else "gemini_native",
            fallback_chain=["elevenlabs_hybrid", "gemini_native"],
            key_status="configured" if keys["elevenlabs"] else "missing_key",
            in_fallback=self.settings.voice_mode == "elevenlabs_hybrid"
            and not keys["elevenlabs"],
            last_error=None
            if keys["elevenlabs"]
            else "ElevenLabs key/voice_id missing; using Gemini native voice",
        )

        self.capabilities["stt"] = ProviderCapabilityStatus(
            capability="stt",
            primary="faster-whisper",
            active="deepgram" if keys["deepgram"] else "faster-whisper",
            fallback_chain=["faster-whisper", "deepgram"],
            key_status="configured" if keys["deepgram"] else "local",
        )

        self.capabilities["tts"] = ProviderCapabilityStatus(
            capability="tts",
            primary="piper",
            active="piper",
            fallback_chain=["piper", "elevenlabs"],
            key_status="local",
        )

        self.capabilities["web_search"] = ProviderCapabilityStatus(
            capability="web_search",
            primary="tavily" if keys["tavily"] else "duckduckgo_ddgs",
            active="tavily" if keys["tavily"] else "duckduckgo_ddgs",
            fallback_chain=["tavily", "duckduckgo_ddgs"],
            key_status="configured" if keys["tavily"] else "missing_key",
            in_fallback=not keys["tavily"],
        )

        self.capabilities["database"] = ProviderCapabilityStatus(
            capability="database",
            primary="sqlite+sqlite-vec",
            active="sqlite+sqlite-vec",
            fallback_chain=["sqlite+sqlite-vec"],
            key_status="local",
        )

        self.capabilities["math_verify"] = ProviderCapabilityStatus(
            capability="math_verify",
            primary="sympy",
            active="sympy",
            fallback_chain=["sympy"],
            key_status="local",
        )

        self.capabilities["whiteboard"] = ProviderCapabilityStatus(
            capability="whiteboard",
            primary="excalidraw",
            active="excalidraw",
            fallback_chain=["excalidraw"],
            key_status="local",
        )

    async def verify_gemini_live_model(self) -> str:
        """Verify GEMINI_LIVE_MODEL via the Gemini models list API (pageSize=1000).

        Falls back to GEMINI_LIVE_FALLBACK_MODEL, then cascaded_local if missing or
        quota-limited, emitting `provider.fallback` on any downgrade.
        """
        cap = self.capabilities["voice_brain"]
        if not is_secret_configured(self.settings.gemini_api_key):
            cap.active = "cascaded_local"
            cap.in_fallback = True
            cap.key_status = "missing_key"
            cap.last_error = "GEMINI_API_KEY missing"
            await self.event_bus.publish(
                "provider.fallback",
                {
                    "capability": "voice_brain",
                    "from": self.settings.gemini_live_model,
                    "to": "cascaded_local",
                    "reason": "missing_key",
                },
                source="provider_manager",
            )
            return cap.active

        try:
            from google import genai  # type: ignore

            client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options={"api_version": "v1beta"},
            )
            self.usage.record_request("gemini_models_list")

            def _list_models() -> set[str]:
                names: set[str] = set()
                for m in client.models.list(config={"page_size": 1000}):
                    raw = getattr(m, "name", "") or ""
                    names.add(raw.removeprefix("models/"))
                return names

            available = await asyncio.to_thread(_list_models)
            primary = self.settings.gemini_live_model
            fallback = self.settings.gemini_live_fallback_model

            if primary in available:
                cap.active = primary
                cap.in_fallback = False
                cap.last_error = None
                return cap.active

            if fallback in available:
                cap.active = fallback
                cap.in_fallback = True
                cap.last_error = f"Primary model '{primary}' not in available models list"
                self.usage.record_fallback(primary)
                await self.event_bus.publish(
                    "provider.fallback",
                    {
                        "capability": "voice_brain",
                        "from": primary,
                        "to": fallback,
                        "reason": "model_unavailable",
                    },
                    source="provider_manager",
                )
                return cap.active

            cap.active = "cascaded_local"
            cap.in_fallback = True
            cap.last_error = "Neither primary nor fallback Gemini Live model available"
            self.usage.record_fallback(primary)
            await self.event_bus.publish(
                "provider.fallback",
                {
                    "capability": "voice_brain",
                    "from": primary,
                    "to": "cascaded_local",
                    "reason": "no_live_model_available",
                },
                source="provider_manager",
            )
            return cap.active

        except Exception as exc:
            logger.warning("Gemini model verification failed; falling back: %s", exc)
            fallback = self.settings.gemini_live_fallback_model
            cap.active = fallback
            cap.in_fallback = True
            cap.last_error = type(exc).__name__
            self.usage.record_failure("gemini")
            self.usage.record_fallback(self.settings.gemini_live_model)
            await self.event_bus.publish(
                "provider.fallback",
                {
                    "capability": "voice_brain",
                    "from": self.settings.gemini_live_model,
                    "to": fallback,
                    "reason": type(exc).__name__,
                },
                source="provider_manager",
            )
            return cap.active

    def get_status(self) -> dict[str, Any]:
        """Return a safe, key-free status report of all providers and usage counters."""
        return {
            "voice_mode": self.settings.voice_mode,
            "voice_name": self.settings.gemini_voice_name,
            "capabilities": {k: v.to_dict() for k, v in self.capabilities.items()},
            "usage": self.usage.snapshot(),
        }
