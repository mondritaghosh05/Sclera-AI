"""Safety tier classification and pending confirmation store for computer_control."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from backend.modules.computer_control.perception.ui_tree import (
    ObservedElement,
    is_sensitive_page,
)

SafetyTier = Literal["auto", "voice_confirm", "manual_only"]

MANUAL_ONLY_ACTION_RE = re.compile(
    r"\b(pay\s*now|complete\s*purchase|place\s*order|checkout|bank|netbanking|wire\s*transfer|delete\s*account|close\s*account|enter\s*password|enter\s*otp)\b",
    re.IGNORECASE,
)

VOICE_CONFIRM_ACTION_RE = re.compile(
    r"\b(submit|post|publish|send|download|delete|remove|buy|add\s*to\s*cart|book|reserve|confirm|unsubscribe)\b",
    re.IGNORECASE,
)

BLOCKED_FINANCIAL_APPS_RE = re.compile(
    r"\b(phonepe|google\s*pay|gpay|paytm|bhim|upi|netbanking|net\s*banking|hdfc|icici|sbi\s*yono|axis\s*bank|kotak|zerodha|groww|upstox|angel\s*one|binance|coinbase|metamask|robinhood|paypal|credential\s*manager|credwiz|1password|bitwarden|lastpass|keepass|dashlane)\b",
    re.IGNORECASE,
)


def is_blocked_financial_app(name_or_title: str) -> tuple[bool, str]:
    """Return (True, reason) if the app, site, or window is on the strict financial/credential blocklist."""
    if not name_or_title:
        return (False, "")
    match = BLOCKED_FINANCIAL_APPS_RE.search(name_or_title)
    if match:
        return (
            True,
            f"'{match.group(0)}' is on the strict financial/credential blocklist (MANUAL_ONLY). Please handle this manually.",
        )
    return (False, "")


def classify_desktop_safety(
    *,
    tool_name: str,
    window_title: str = "",
    process_name: str = "",
    target_name: str = "",
    is_password: bool = False,
    press_enter: bool = False,
) -> tuple[SafetyTier, str]:
    """Classify desktop UIA action into AUTO, VOICE_CONFIRM, or MANUAL_ONLY."""
    for candidate in (window_title, process_name, target_name):
        blocked, reason = is_blocked_financial_app(candidate)
        if blocked:
            return ("manual_only", reason)

    if is_password:
        return (
            "manual_only",
            f"Target control '{target_name or 'password field'}' is a password/credential field. Please enter it manually.",
        )

    if tool_name == "desktop_send_message":
        return (
            "voice_confirm",
            f"Send message in {window_title or process_name or 'active chat'}"
            + (f" ({target_name})" if target_name else "")
            + ".",
        )

    if tool_name == "desktop_click" and VOICE_CONFIRM_ACTION_RE.search(target_name):
        return (
            "voice_confirm",
            f"Click '{target_name}' in {window_title or process_name or 'desktop app'}.",
        )

    # desktop_type is AUTO (typing search queries or drafting text); actual sending uses desktop_send_message
    return ("auto", "")


def classify_file_safety(
    *,
    operation: Literal["list", "create_folder", "copy", "move_or_rename"],
    source: str = "",
    destination: str = "",
    destination_exists: bool = False,
) -> tuple[SafetyTier, str]:
    """Classify local file/folder operations into AUTO or VOICE_CONFIRM."""
    if operation == "move_or_rename":
        return (
            "voice_confirm",
            f"Move/rename '{source}' to '{destination}'.",
        )
    if operation == "copy" and destination_exists:
        return (
            "voice_confirm",
            f"Overwrite existing file '{destination}' by copying '{source}'.",
        )
    return ("auto", "")


def classify_action_safety(
    *,
    tool_name: str,
    target_element: ObservedElement | None = None,
    target_text: str = "",
    url: str = "",
    title: str = "",
    press_enter: bool = False,
) -> tuple[SafetyTier, str]:
    """Determine whether an action is AUTO, VOICE_CONFIRM, or MANUAL_ONLY."""
    label = target_element.label if target_element else target_text

    if target_element and target_element.sensitive:
        return (
            "manual_only",
            f"Target field '{label or 'sensitive input'}' is a password/OTP/payment field. Handing control to the user.",
        )

    if MANUAL_ONLY_ACTION_RE.search(label):
        return (
            "manual_only",
            f"Action '{label}' involves payment, banking, or account deletion and must be done manually.",
        )

    if is_sensitive_page(url, title) and tool_name in ("browser_click", "browser_type"):
        return (
            "manual_only",
            "Current page is a sensitive sign-in, payment, or banking screen. Handing control to the user.",
        )

    if tool_name == "browser_download":
        return (
            "voice_confirm",
            f"Download file from '{label or target_text or 'selected link'}'.",
        )

    if tool_name == "browser_click" and VOICE_CONFIRM_ACTION_RE.search(label):
        return (
            "voice_confirm",
            f"Click '{label}' on {title or url}.",
        )

    if tool_name == "browser_type" and press_enter and target_element:
        # Typing in a search box + Enter is AUTO; submitting non-search forms asks confirmation
        is_search = (
            target_element.type == "search"
            or "search" in target_element.label.lower()
            or target_element.role == "combobox"
        )
        if not is_search and VOICE_CONFIRM_ACTION_RE.search(label):
            return (
                "voice_confirm",
                f"Type and submit '{label}'.",
            )

    return ("auto", "")


@dataclass(slots=True)
class PendingConfirmation:
    """Stored side-effecting action awaiting user voice or UI confirmation."""

    id: str
    tool_name: str
    summary: str
    args: dict[str, Any]
    executor: Callable[[], Awaitable[dict[str, Any]]]
    details: dict[str, Any] = field(default_factory=dict)


class ConfirmationStore:
    """In-memory store for pending VOICE_CONFIRM browser actions."""

    def __init__(self) -> None:
        self._pending: dict[str, PendingConfirmation] = {}

    def create(
        self,
        *,
        tool_name: str,
        summary: str,
        args: dict[str, Any],
        executor: Callable[[], Awaitable[dict[str, Any]]],
        details: dict[str, Any] | None = None,
    ) -> PendingConfirmation:
        cid = uuid.uuid4().hex[:10]
        item = PendingConfirmation(
            id=cid,
            tool_name=tool_name,
            summary=summary,
            args=args,
            executor=executor,
            details=details or {},
        )
        self._pending[cid] = item
        return item

    def pop(self, confirmation_id: str | None = None) -> PendingConfirmation | None:
        if confirmation_id and confirmation_id in self._pending:
            return self._pending.pop(confirmation_id)
        if not confirmation_id and self._pending:
            last_key = next(reversed(self._pending))
            return self._pending.pop(last_key)
        return None

    def clear(self) -> None:
        self._pending.clear()

    def list_pending(self) -> list[dict[str, Any]]:
        return [
            {"id": p.id, "tool_name": p.tool_name, "summary": p.summary, "details": p.details}
            for p in self._pending.values()
        ]
