"""Core orchestrator wiring EventBus, ToolRegistry, ProviderManager, Safety, and Memory."""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.config import Settings, get_settings, resolve_user_name
from backend.core.event_bus import EventBus
from backend.core.memory import MemoryManager
from backend.core.persona import build_system_prompt
from backend.core.providers import ProviderManager
from backend.core.safety import SafetyGateError, SafetyManager
from backend.core.tool_registry import ToolRegistry
from backend.modules.computer_control.module import ComputerControlModule

logger = logging.getLogger("sclera.orchestrator")

ModeName = Literal["learn", "assist"]


class HelloToolInput(BaseModel):
    """Input schema for the Phase 0 end-to-end hello tool."""

    name: str | None = Field(
        default=None,
        description="Optional name to greet. Defaults to resolved user name.",
    )


class SwitchModeInput(BaseModel):
    """Input schema for switching between Student Mode (learn) and Professional Mode (assist)."""

    mode: ModeName = Field(description="Target mode: 'learn' (Student) or 'assist' (Professional).")


class CoreOrchestrator:
    """Central coordinator for tools, events, modes, providers, and safety."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.event_bus = EventBus()
        self.tool_registry = ToolRegistry()
        self.providers = ProviderManager(self.settings, self.event_bus)
        self.safety = SafetyManager()
        self.memory = MemoryManager()
        self.computer_control = ComputerControlModule(
            settings=self.settings,
            event_bus=self.event_bus,
            safety=self.safety,
            memory=self.memory,
        )
        self._register_core_tools()
        self.computer_control.register_tools(self.tool_registry)

    def _register_core_tools(self) -> None:
        """Register core built-in tools."""
        self.tool_registry.register(
            name="hello_sclera",
            description="Verify core tool execution, event emission, and user greeting.",
            handler=self._handle_hello_tool,
            input_model=HelloToolInput,
            module_id="core",
            modes_enabled=("learn", "assist"),
            side_effects=False,
            safety_tier="auto",
        )
        self.tool_registry.register(
            name="switch_mode",
            description="Switch Sclera between Student Mode ('learn') and Professional Mode ('assist').",
            handler=self._handle_switch_mode_tool,
            input_model=SwitchModeInput,
            module_id="core",
            modes_enabled=("learn", "assist"),
            side_effects=False,
            safety_tier="auto",
        )

    async def _handle_switch_mode_tool(self, mode: ModeName) -> dict[str, Any]:
        return await self.set_mode(mode, source="voice.tool")

    async def _handle_hello_tool(self, name: str | None = None) -> dict[str, Any]:
        resolved = name.strip() if name and name.strip() else self.get_user_name()
        greeting = f"Hello, {resolved}! Sclera is ready." if resolved else "Hello! Sclera is ready."
        return {
            "greeting": greeting,
            "resolved_user_name": resolved,
            "mode": self.memory.active_mode,
            "voice_mode": self.settings.voice_mode,
        }

    async def shutdown(self) -> None:
        """Gracefully close module resources."""
        await self.computer_control.close()

    def get_user_name(self) -> str | None:
        """Resolve user display name using the configured priority order."""
        return resolve_user_name(
            self.settings.user_name,
            profile_override=self.memory.profile_name_override,
        )

    def get_system_prompt(self, taste_summary: str = "") -> str:
        return build_system_prompt(
            mode=self.memory.active_mode,
            user_name=self.get_user_name(),
            user_language=self.settings.user_language,
            taste_summary=taste_summary,
        )

    async def set_mode(self, mode: ModeName, source: str = "api") -> dict[str, Any]:
        previous = self.memory.active_mode
        self.memory.set_active_mode(mode)
        await self.event_bus.publish(
            "mode.changed",
            {"previous": previous, "current": mode},
            source=source,
        )
        return {"previous": previous, "current": mode}

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        confirmed: bool = False,
        is_remote: bool = False,
        source: str = "orchestrator",
    ) -> Any:
        """Execute a registered tool with safety checks, audit logging, and event emission."""
        tool_def = self.tool_registry.get(tool_name)
        if is_remote and tool_def.module_id == "computer_control":
            msg = (
                f"Action '{tool_def.name}' is MANUAL_ONLY / disabled for remote tunnel sessions "
                "to protect the host PC."
            )
            self.safety.record(
                tool_name=tool_def.name,
                module_id=tool_def.module_id,
                safety_tier="manual_only",
                status="blocked",
                summary=msg,
            )
            await self.event_bus.publish(
                "tool.blocked",
                {"tool": tool_def.name, "reason": msg, "remote": True},
                source=source,
            )
            raise SafetyGateError(msg)

        try:
            self.safety.check_gate(
                tool_name=tool_def.name,
                safety_tier=tool_def.safety_tier,
                confirmed=confirmed,
            )
        except SafetyGateError as exc:
            self.safety.record(
                tool_name=tool_def.name,
                module_id=tool_def.module_id,
                safety_tier=tool_def.safety_tier,
                status="blocked",
                summary=str(exc),
            )
            await self.event_bus.publish(
                "tool.blocked",
                {"tool": tool_def.name, "reason": str(exc)},
                source=source,
            )
            raise

        try:
            result = await self.tool_registry.execute(
                tool_name,
                arguments=arguments,
                context={"mode": self.memory.active_mode, "user_name": self.get_user_name()},
            )
            self.safety.record(
                tool_name=tool_def.name,
                module_id=tool_def.module_id,
                safety_tier=tool_def.safety_tier,
                status="executed",
                summary=f"Executed {tool_def.name}",
            )
            await self.event_bus.publish(
                "tool.executed",
                {"tool": tool_def.name, "module_id": tool_def.module_id},
                source=source,
            )
            return result
        except Exception as exc:
            self.safety.record(
                tool_name=tool_def.name,
                module_id=tool_def.module_id,
                safety_tier=tool_def.safety_tier,
                status="failed",
                summary=f"{type(exc).__name__}: {exc}",
            )
            await self.event_bus.publish(
                "tool.failed",
                {"tool": tool_def.name, "error": type(exc).__name__},
                source=source,
            )
            raise
