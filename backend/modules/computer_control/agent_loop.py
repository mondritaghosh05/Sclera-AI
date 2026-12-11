"""Observe -> Reason -> Act -> Verify loop for universal browser control."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from backend.core.event_bus import EventBus
from backend.core.safety import SafetyGateError, SafetyManager
from backend.modules.computer_control.actions.browser import BrowserSessionManager
from backend.modules.computer_control.safety import (
    ConfirmationStore,
    SafetyTier,
    classify_action_safety,
)

logger = logging.getLogger("sclera.computer_control.agent_loop")


class ComputerAgentLoop:
    """Executes browser actions with safety tiers, kill-switch checks, and auto re-observe."""

    def __init__(
        self,
        *,
        browser: BrowserSessionManager,
        event_bus: EventBus,
        safety: SafetyManager,
    ) -> None:
        self.browser = browser
        self.event_bus = event_bus
        self.safety = safety
        self.confirmations = ConfirmationStore()

    async def run_step(
        self,
        *,
        tool_name: str,
        summary: str,
        action_fn: Callable[[], Awaitable[dict[str, Any]]],
        target_id_or_text: str = "",
        press_enter: bool = False,
        args: dict[str, Any] | None = None,
        bypass_confirm: bool = False,
    ) -> dict[str, Any]:
        """Run one Observe -> Safety Check -> Act -> Verify/Re-observe cycle."""
        if self.safety.kill_switch_active:
            raise SafetyGateError("Computer control halted: global kill switch is active.")

        page = await self.browser.ensure_page()
        url = page.url
        try:
            title = await page.title()
        except Exception:
            title = ""

        target_el = (
            self.browser.find_cached_element(target_id_or_text)
            if target_id_or_text
            else None
        )
        tier, reason = classify_action_safety(
            tool_name=tool_name,
            target_element=target_el,
            target_text=target_id_or_text,
            url=url,
            title=title,
            press_enter=press_enter,
        )

        if tier == "manual_only":
            self.safety.record(
                tool_name=tool_name,
                module_id="computer_control",
                safety_tier="manual_only",
                status="blocked",
                summary=reason,
            )
            await self.event_bus.publish(
                "computer.action",
                {"tool": tool_name, "status": "blocked", "summary": reason},
                source="computer_control",
            )
            return {
                "verified": False,
                "status": "manual_only",
                "actual_state": "blocked_manual_only",
                "error": reason,
                "message": reason,
            }

        if tier == "voice_confirm" and not bypass_confirm:
            async def _execute_confirmed() -> dict[str, Any]:
                return await self.run_step(
                    tool_name=tool_name,
                    summary=summary,
                    action_fn=action_fn,
                    target_id_or_text=target_id_or_text,
                    press_enter=press_enter,
                    args=args,
                    bypass_confirm=True,
                )

            pending = self.confirmations.create(
                tool_name=tool_name,
                summary=reason or summary,
                args=args or {},
                executor=_execute_confirmed,
                details={"url": url, "title": title},
            )
            await self.event_bus.publish(
                "computer.confirmation_required",
                {
                    "confirmation_id": pending.id,
                    "tool": tool_name,
                    "summary": pending.summary,
                    "details": pending.details,
                },
                source="computer_control",
            )
            return {
                "verified": False,
                "status": "awaiting_confirmation",
                "confirmation_id": pending.id,
                "summary": pending.summary,
                "actual_state": "awaiting_user_confirmation",
                "error": None,
                "instruction": (
                    f"Read back this exact action to the user and ask for a spoken yes or UI confirmation: "
                    f"'{pending.summary}'. Then call confirm_pending_action(confirmation_id='{pending.id}', approved=True/False)."
                ),
            }

        # Act
        await self.event_bus.publish(
            "computer.action",
            {"tool": tool_name, "status": "running", "summary": summary},
            source="computer_control",
        )
        try:
            action_result = await action_fn()
            if self.safety.kill_switch_active:
                raise SafetyGateError("Cancelled by global kill switch.")

            if isinstance(action_result, dict) and action_result.get("browser_closed"):
                await self.event_bus.publish(
                    "computer.action",
                    {
                        "tool": tool_name,
                        "status": "completed",
                        "summary": summary,
                        "url": "",
                    },
                    source="computer_control",
                )
                return {
                    "verified": True,
                    "status": "ok",
                    "actual_state": "Browser window closed (0 tabs remaining)",
                    "error": None,
                    "action": action_result,
                    "tab_count": 0,
                    "url": "",
                }

            observed = await self.browser.settle_and_observe()
            await self.event_bus.publish(
                "computer.action",
                {
                    "tool": tool_name,
                    "status": "completed",
                    "summary": summary,
                    "url": observed["url"],
                },
                source="computer_control",
            )
            return {
                "verified": True,
                "status": "ok",
                "actual_state": f"Active page: {observed['title'] or observed['url']} ({observed['tab_count']} tab(s))",
                "error": None,
                "action": action_result,
                **observed,
            }
        except asyncio.CancelledError:
            await self.event_bus.publish(
                "computer.action",
                {"tool": tool_name, "status": "cancelled", "summary": summary},
                source="computer_control",
            )
            raise
        except Exception as exc:
            await self.event_bus.publish(
                "computer.action",
                {
                    "tool": tool_name,
                    "status": "failed",
                    "summary": f"{summary} ({exc})",
                },
                source="computer_control",
            )
            raise

    async def resolve_confirmation(
        self,
        *,
        confirmation_id: str | None = None,
        approved: bool = False,
    ) -> dict[str, Any]:
        pending = self.confirmations.pop(confirmation_id)
        if pending is None:
            return {"status": "not_found", "message": "No pending confirmation found."}

        await self.event_bus.publish(
            "computer.confirmation_resolved",
            {
                "confirmation_id": pending.id,
                "approved": approved,
                "tool": pending.tool_name,
            },
            source="computer_control",
        )

        if not approved:
            self.safety.record(
                tool_name=pending.tool_name,
                module_id="computer_control",
                safety_tier="voice_confirm",
                status="denied",
                summary=f"User declined: {pending.summary}",
            )
            return {"status": "cancelled", "message": f"Cancelled: {pending.summary}"}

        self.safety.record(
            tool_name=pending.tool_name,
            module_id="computer_control",
            safety_tier="voice_confirm",
            status="confirmed",
            summary=f"User confirmed: {pending.summary}",
        )
        return await pending.executor()

    async def run_guarded_step(
        self,
        *,
        tool_name: str,
        summary: str,
        tier: SafetyTier,
        reason: str,
        action_fn: Callable[[], Awaitable[dict[str, Any]]],
        args: dict[str, Any] | None = None,
        bypass_confirm: bool = False,
    ) -> dict[str, Any]:
        """Run a desktop or file action through kill-switch, safety tiers, and ActionLog."""
        if self.safety.kill_switch_active:
            raise SafetyGateError("Computer control halted: global kill switch is active.")

        if tier == "manual_only":
            self.safety.record(
                tool_name=tool_name,
                module_id="computer_control",
                safety_tier="manual_only",
                status="blocked",
                summary=reason,
            )
            await self.event_bus.publish(
                "computer.action",
                {"tool": tool_name, "status": "blocked", "summary": reason},
                source="computer_control",
            )
            return {
                "verified": False,
                "status": "manual_only",
                "actual_state": "blocked_manual_only",
                "error": reason,
                "message": reason,
            }

        if tier == "voice_confirm" and not bypass_confirm:
            async def _execute_confirmed() -> dict[str, Any]:
                return await self.run_guarded_step(
                    tool_name=tool_name,
                    summary=summary,
                    tier=tier,
                    reason=reason,
                    action_fn=action_fn,
                    args=args,
                    bypass_confirm=True,
                )

            pending = self.confirmations.create(
                tool_name=tool_name,
                summary=reason or summary,
                args=args or {},
                executor=_execute_confirmed,
            )
            await self.event_bus.publish(
                "computer.confirmation_required",
                {
                    "confirmation_id": pending.id,
                    "tool": tool_name,
                    "summary": pending.summary,
                    "details": pending.details,
                },
                source="computer_control",
            )
            return {
                "verified": False,
                "status": "awaiting_confirmation",
                "confirmation_id": pending.id,
                "summary": pending.summary,
                "actual_state": "awaiting_user_confirmation",
                "error": None,
                "instruction": (
                    f"Read back this exact action to the user and ask for confirmation: "
                    f"'{pending.summary}'. Then call confirm_pending_action(confirmation_id='{pending.id}', approved=True/False)."
                ),
            }

        await self.event_bus.publish(
            "computer.action",
            {"tool": tool_name, "status": "running", "summary": summary},
            source="computer_control",
        )
        try:
            res = await action_fn()
            verified = bool(res.get("verified", True)) if isinstance(res, dict) else True
            err = res.get("error") if isinstance(res, dict) else None
            await self.event_bus.publish(
                "computer.action",
                {
                    "tool": tool_name,
                    "status": "completed" if verified else "failed",
                    "summary": summary if verified else f"{summary} ({err})",
                },
                source="computer_control",
            )
            if isinstance(res, dict):
                res.setdefault("verified", verified)
                res.setdefault("actual_state", summary)
                res.setdefault("error", err)
            return res
        except Exception as exc:
            await self.event_bus.publish(
                "computer.action",
                {"tool": tool_name, "status": "failed", "summary": f"{summary} ({exc})"},
                source="computer_control",
            )
            raise
