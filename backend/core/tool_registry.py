"""Typed tool registry for ScleraAI. Everything is a tool with a JSON schema."""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, ValidationError

logger = logging.getLogger("sclera.tool_registry")

ModeName = Literal["learn", "assist"]
SafetyTier = Literal["auto", "voice_confirm", "manual_only"]
ToolCallable = Callable[..., Any | Awaitable[Any]]


@dataclass(slots=True)
class ToolDefinition:
    """Metadata, JSON schema, and handler for a registered tool."""

    name: str
    description: str
    handler: ToolCallable
    parameters_schema: dict[str, Any]
    module_id: str = "core"
    modes_enabled: tuple[ModeName, ...] = ("learn", "assist")
    side_effects: bool = False
    safety_tier: SafetyTier = "auto"
    non_blocking: bool = False
    input_model: type[BaseModel] | None = None

    def to_declaration(self) -> dict[str, Any]:
        """Return a JSON-schema tool declaration suitable for LLM function calling."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters_schema,
            "non_blocking": self.non_blocking,
            "safety_tier": self.safety_tier,
        }


class ToolNotFoundError(KeyError):
    """Raised when a requested tool is not registered."""


class ToolValidationError(ValueError):
    """Raised when tool arguments fail schema validation."""


class ToolRegistry:
    """Central registry for all ScleraAI tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(
        self,
        name: str,
        description: str,
        handler: ToolCallable,
        *,
        input_model: type[BaseModel] | None = None,
        parameters_schema: dict[str, Any] | None = None,
        module_id: str = "core",
        modes_enabled: tuple[ModeName, ...] = ("learn", "assist"),
        side_effects: bool = False,
        safety_tier: SafetyTier = "auto",
        non_blocking: bool = False,
    ) -> ToolDefinition:
        """Register a typed tool in the central registry."""
        if input_model is not None:
            schema = input_model.model_json_schema()
            schema.pop("title", None)
        elif parameters_schema is not None:
            schema = parameters_schema
        else:
            schema = {"type": "object", "properties": {}}

        tool_def = ToolDefinition(
            name=name,
            description=description,
            handler=handler,
            parameters_schema=schema,
            module_id=module_id,
            modes_enabled=modes_enabled,
            side_effects=side_effects,
            safety_tier=safety_tier,
            non_blocking=non_blocking,
            input_model=input_model,
        )
        self._tools[name] = tool_def
        logger.debug("Registered tool %s (module=%s)", name, module_id)
        return tool_def

    def get(self, name: str) -> ToolDefinition:
        """Fetch a tool definition by name or raise ToolNotFoundError."""
        if name not in self._tools:
            raise ToolNotFoundError(f"Tool '{name}' is not registered.")
        return self._tools[name]

    def list_tools(self, mode: ModeName | None = None) -> list[ToolDefinition]:
        """Return all registered tools, optionally filtered by mode."""
        tools = list(self._tools.values())
        if mode is not None:
            tools = [t for t in tools if mode in t.modes_enabled]
        return tools

    def declarations(self, mode: ModeName | None = None) -> list[dict[str, Any]]:
        """Return JSON-schema declarations for tools enabled in the given mode."""
        return [t.to_declaration() for t in self.list_tools(mode=mode)]

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> Any:
        """Validate arguments and invoke the tool handler."""
        tool_def = self.get(name)
        raw_args = arguments or {}

        if tool_def.input_model is not None:
            try:
                parsed = tool_def.input_model.model_validate(raw_args)
                kwargs = parsed.model_dump()
            except ValidationError as exc:
                raise ToolValidationError(str(exc)) from exc
        else:
            kwargs = dict(raw_args)

        sig = inspect.signature(tool_def.handler)
        if "context" in sig.parameters:
            kwargs["context"] = context or {}

        result = tool_def.handler(**kwargs)
        if inspect.isawaitable(result):
            return await result
        return result
