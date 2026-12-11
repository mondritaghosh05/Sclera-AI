"""Application configuration and runtime user name resolution for ScleraAI."""

from __future__ import annotations

import ctypes
import getpass
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent
ENV_FILE = BACKEND_DIR / ".env"


def is_secret_configured(value: Optional[str]) -> bool:
    """Return True if an API key or secret is non-empty and not a placeholder."""
    if not value:
        return False
    stripped = value.strip()
    if not stripped:
        return False
    if stripped.upper().startswith("PASTE_") and stripped.upper().endswith("_HERE"):
        return False
    return True


def _get_windows_display_name() -> Optional[str]:
    """Resolve the current Windows user's display name via GetUserNameExW(NameDisplay)."""
    if os.name != "nt":
        return None
    try:
        secur32 = ctypes.windll.secur32  # type: ignore[attr-defined]
        name_display = 3  # EXTENDED_NAME_FORMAT.NameDisplay
        size = ctypes.c_ulong(0)
        secur32.GetUserNameExW(name_display, None, ctypes.byref(size))
        if size.value > 0:
            buf = ctypes.create_unicode_buffer(size.value)
            if secur32.GetUserNameExW(name_display, buf, ctypes.byref(size)):
                val = buf.value.strip()
                if val:
                    return val
    except Exception:
        pass
    return None


def _get_os_username() -> Optional[str]:
    """Resolve OS display name first, falling back to os.getlogin() / getpass.getuser()."""
    display = _get_windows_display_name()
    if display:
        return display
    for fn in (os.getlogin, getpass.getuser):
        try:
            name = fn()
            if name and name.strip():
                return name.strip()
        except Exception:
            continue
    return None


def resolve_user_name(
    env_user_name: Optional[str],
    profile_override: Optional[str] = None,
) -> Optional[str]:
    """Resolve the user's display name in strict priority order.

    1. Saved profile memory override (e.g. "Call me <name>").
    2. Explicit non-"Auto" USER_NAME value in backend/.env.
    3. Current Windows OS user display name (GetUserNameExW -> os.getlogin -> getpass.getuser).
    4. None if unresolved (UI omits comma and name).
    """
    if profile_override and profile_override.strip():
        return profile_override.strip()

    if env_user_name:
        cleaned = env_user_name.strip()
        if cleaned and cleaned.lower() != "auto":
            return cleaned

    return _get_os_username()


class Settings(BaseSettings):
    """Typed application settings loaded from backend/.env and environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Secrets (never serialize or log these values)
    gemini_api_key: str = Field(default="", repr=False)
    elevenlabs_api_key: str = Field(default="", repr=False)
    elevenlabs_voice_id: str = Field(default="", repr=False)
    tavily_api_key: str = Field(default="", repr=False)
    deepgram_api_key: str = Field(default="", repr=False)

    # Voice & Model configuration
    gemini_live_model: str = "gemini-4-live"
    gemini_live_fallback_model: str = "gemini-2.5-flash-native-audio-latest"
    gemini_voice_name: str = "Sulafat"
    voice_mode: Literal["gemini_native", "elevenlabs_hybrid", "cascaded"] = "gemini_native"

    # User & Locale
    user_name: str = "Auto"
    user_language: str = ""

    # Computer control
    chrome_cdp_url: str = ""

    # Server & Storage
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    database_url: str = "sqlite+aiosqlite:///./sclera.db"

    @field_validator(
        "gemini_api_key",
        "elevenlabs_api_key",
        "elevenlabs_voice_id",
        "tavily_api_key",
        "deepgram_api_key",
        mode="before",
    )
    @classmethod
    def _strip_secret_quotes_and_whitespace(cls, v: object) -> str:
        if v is None:
            return ""
        return str(v).strip().strip('"').strip("'").strip()

    def provider_key_status(self) -> dict[str, bool]:
        """Return boolean configuration status for each provider key without exposing values."""
        return {
            "gemini": is_secret_configured(self.gemini_api_key),
            "elevenlabs": is_secret_configured(self.elevenlabs_api_key)
            and is_secret_configured(self.elevenlabs_voice_id),
            "tavily": is_secret_configured(self.tavily_api_key),
            "deepgram": is_secret_configured(self.deepgram_api_key),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
