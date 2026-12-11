"""Global safety gates, kill switch, and user-visible tool audit log."""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

SafetyTier = Literal["auto", "voice_confirm", "manual_only"]


@dataclass(slots=True)
class AuditEntry:
    """Single user-visible audit log record for a tool invocation."""

    id: str
    tool_name: str
    module_id: str
    safety_tier: SafetyTier
    status: Literal["executed", "blocked", "confirmed", "denied", "failed"]
    summary: str
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool_name": self.tool_name,
            "module_id": self.module_id,
            "safety_tier": self.safety_tier,
            "status": self.status,
            "summary": self.summary,
            "timestamp": self.timestamp,
            "details": self.details,
        }


class SafetyGateError(PermissionError):
    """Raised when a tool call is blocked by a safety gate or kill switch."""


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", "testserver"}


def is_remote_host(host_header: str | None) -> bool:
    """Return True when a request arrives via a remote tunnel or non-localhost Host."""
    if not host_header:
        return False
    raw = host_header.strip().lower()
    if "trycloudflare.com" in raw:
        return True
    # Strip port (handle IPv6 [::1]:8000 or host:port)
    if raw.startswith("["):
        hostname = raw.split("]")[0] + "]"
    else:
        hostname = raw.split(":")[0]
    return hostname not in _LOCAL_HOSTS


class SafetyManager:
    """Enforces safety tiers, global kill switch, and audit logging."""

    def __init__(self, audit_limit: int = 500) -> None:
        self._killed = False
        self._audit_log: deque[AuditEntry] = deque(maxlen=audit_limit)

    @property
    def kill_switch_active(self) -> bool:
        return self._killed

    def trigger_kill_switch(self, reason: str = "user_requested") -> None:
        self._killed = True
        self.record(
            tool_name="kill_switch",
            module_id="core",
            safety_tier="auto",
            status="executed",
            summary=f"Kill switch activated ({reason})",
        )

    def reset_kill_switch(self) -> None:
        self._killed = False

    def check_gate(
        self,
        tool_name: str,
        safety_tier: SafetyTier,
        confirmed: bool = False,
    ) -> None:
        """Verify whether a tool call is allowed to proceed."""
        if self._killed:
            raise SafetyGateError(
                f"Action '{tool_name}' blocked: global kill switch is active."
            )
        if safety_tier == "manual_only":
            raise SafetyGateError(
                f"Action '{tool_name}' is MANUAL ONLY and must be completed by the user."
            )
        if safety_tier == "voice_confirm" and not confirmed:
            raise SafetyGateError(
                f"Action '{tool_name}' requires explicit user confirmation."
            )

    def record(
        self,
        *,
        tool_name: str,
        module_id: str,
        safety_tier: SafetyTier,
        status: Literal["executed", "blocked", "confirmed", "denied", "failed"],
        summary: str,
        details: dict[str, Any] | None = None,
    ) -> AuditEntry:
        entry = AuditEntry(
            id=uuid.uuid4().hex[:12],
            tool_name=tool_name,
            module_id=module_id,
            safety_tier=safety_tier,
            status=status,
            summary=summary,
            details=details or {},
        )
        self._audit_log.append(entry)
        return entry

    def get_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        items = list(self._audit_log)[-limit:]
        return [item.to_dict() for item in reversed(items)]
