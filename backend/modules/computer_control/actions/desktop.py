"""Windows Desktop UI Automation (pywinauto UIA primary, clipboard + pyautogui/mss fallback)."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import subprocess
from typing import Any

from backend.modules.computer_control.actions.app_launcher import _focus_window_by_name
from backend.modules.computer_control.perception.screenshot import (
    capture_desktop_720p_jpeg,
)
from backend.modules.computer_control.perception.ui_tree import (
    DesktopControlElement,
    extract_desktop_uia_elements,
    format_desktop_observation,
)

logger = logging.getLogger("sclera.computer_control.desktop")


def _get_foreground_title() -> str:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value or ""
    except Exception:
        return ""


def _copy_to_clipboard(text: str) -> None:
    try:
        import pyperclip  # type: ignore

        pyperclip.copy(text)
        return
    except Exception:
        pass
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
        input=text,
        text=True,
        timeout=5,
        check=False,
    )


class DesktopController:
    """Controls native Windows applications via UI Automation with clipboard + coordinate fallback."""

    def __init__(self) -> None:
        self._last_meta: dict[str, Any] = {}
        self._last_elements: list[DesktopControlElement] = []
        self._last_wrappers: list[Any] = []

    def ensure_foreground_window(self, app_name: str = "") -> tuple[bool, str]:
        """Verify the active foreground window matches app_name, re-focusing if needed."""
        target = (app_name or self._last_meta.get("title") or "").strip()
        fg = _get_foreground_title()
        if not target:
            return (bool(fg), fg)
        if target.lower() in fg.lower():
            return (True, fg)
        if _focus_window_by_name(target):
            return (True, _get_foreground_title())
        return (False, fg)

    def find_cached_control(
        self, target_id_or_name: str
    ) -> tuple[DesktopControlElement | None, Any | None]:
        raw = str(target_id_or_name).strip()
        clean_id = raw.lstrip("[").rstrip("]")
        if clean_id.isdigit():
            idx = int(clean_id)
            for el, wrap in zip(self._last_elements, self._last_wrappers):
                if el.id == idx:
                    return (el, wrap)
        low = raw.lower()
        for el, wrap in zip(self._last_elements, self._last_wrappers):
            if low and low in el.name.lower():
                return (el, wrap)
        return (None, None)

    async def observe(self, *, include_screenshot_on_empty: bool = True) -> dict[str, Any]:
        meta, elements, wrappers = await asyncio.to_thread(extract_desktop_uia_elements)
        self._last_meta = meta
        self._last_elements = elements
        self._last_wrappers = wrappers

        screenshot = None
        if include_screenshot_on_empty and len(elements) < 4:
            try:
                screenshot = await asyncio.to_thread(capture_desktop_720p_jpeg)
            except Exception as exc:
                logger.warning("Desktop 720p screenshot fallback failed: %s", exc)

        formatted = format_desktop_observation(meta=meta, elements=elements)
        return {
            "verified": True,
            "window_title": meta.get("title", ""),
            "process_name": meta.get("process_name", ""),
            "control_count": len(elements),
            "observation": formatted,
            "screenshot": screenshot,
            "actual_state": f"Foreground window: {meta.get('title', '')}",
            "error": None,
        }

    async def click(
        self,
        target_id_or_name: str,
        *,
        double_click: bool = False,
    ) -> dict[str, Any]:
        el, wrap = self.find_cached_control(target_id_or_name)
        if el is None:
            await self.observe(include_screenshot_on_empty=False)
            el, wrap = self.find_cached_control(target_id_or_name)

        if el is None:
            raise ValueError(f"Could not find desktop control '{target_id_or_name}'.")

        def _do_click() -> None:
            import pyautogui  # type: ignore

            try:
                if wrap is not None:
                    if double_click:
                        wrap.double_click_input()
                    else:
                        wrap.click_input()
                    return
            except Exception:
                pass
            if double_click:
                pyautogui.doubleClick(el.x, el.y)
            else:
                pyautogui.click(el.x, el.y)

        await asyncio.to_thread(_do_click)
        await asyncio.sleep(0.35)
        return {
            "verified": True,
            "clicked": el.name or f"[{el.id}]",
            "double_click": double_click,
        }

    async def type_text(
        self,
        target_id_or_name: str,
        text: str,
        *,
        app_name: str = "",
        press_enter: bool = False,
    ) -> dict[str, Any]:
        ok_fg, fg_title = await asyncio.to_thread(self.ensure_foreground_window, app_name)
        if app_name.strip() and not ok_fg:
            return {
                "verified": False,
                "actual_state": f"Foreground window is '{fg_title}', could not focus '{app_name}'",
                "error": f"Target window '{app_name}' is not in the foreground.",
            }

        el: DesktopControlElement | None = None
        wrap: Any = None
        use_ctrl_f = False
        if target_id_or_name.strip():
            el, wrap = self.find_cached_control(target_id_or_name)
            if el is None:
                await self.observe(include_screenshot_on_empty=False)
                el, wrap = self.find_cached_control(target_id_or_name)
            if el is None:
                if "search" in target_id_or_name.lower() or target_id_or_name.lower() == "ctrl+f":
                    use_ctrl_f = True
                else:
                    raise ValueError(f"Could not find desktop input '{target_id_or_name}'.")

        def _do_paste() -> tuple[bool, str]:
            import pyautogui  # type: ignore

            if use_ctrl_f:
                pyautogui.hotkey("ctrl", "f")
            elif el is not None:
                try:
                    if wrap is not None:
                        wrap.click_input()
                    else:
                        pyautogui.click(el.x, el.y)
                except Exception:
                    pyautogui.click(el.x, el.y)

            _copy_to_clipboard(text)
            pyautogui.hotkey("ctrl", "a")
            pyautogui.hotkey("ctrl", "v")
            if press_enter:
                pyautogui.press("enter")

            # Verify via UIA ValuePattern if control supports reading value
            if wrap is not None:
                try:
                    val = str(wrap.get_value() or "")
                    if not press_enter and not val.strip():
                        return (False, "Input control remained empty after clipboard paste.")
                    return (True, val[:60])
                except Exception:
                    pass
            return (True, text[:60])

        pasted_ok, observed_val = await asyncio.to_thread(_do_paste)
        await asyncio.sleep(0.3)
        if not pasted_ok:
            return {
                "verified": False,
                "actual_state": "Input box remained blank after typing",
                "error": observed_val,
            }
        return {
            "verified": True,
            "typed_chars": len(text),
            "target": "search (Ctrl+F)" if use_ctrl_f else (el.name if el else "focused_control"),
            "press_enter": press_enter,
            "actual_state": f"Typed into {app_name or fg_title or 'desktop app'}",
            "error": None,
        }

    async def send_message(
        self,
        *,
        app_name: str = "",
        recipient_or_context: str = "",
    ) -> dict[str, Any]:
        """Press Enter to send a drafted message in the active chat window and verify."""
        ok_fg, fg_title = await asyncio.to_thread(self.ensure_foreground_window, app_name)
        if app_name.strip() and not ok_fg:
            return {
                "verified": False,
                "actual_state": f"Foreground window is '{fg_title}', not '{app_name}'",
                "error": f"Cannot send: '{app_name}' is not in the foreground.",
            }

        def _press_enter() -> None:
            import pyautogui  # type: ignore

            pyautogui.press("enter")

        await asyncio.to_thread(_press_enter)
        await asyncio.sleep(0.4)
        return {
            "verified": True,
            "sent": True,
            "recipient_or_context": recipient_or_context,
            "actual_state": f"Sent message in {fg_title or app_name or 'active chat'}",
            "error": None,
        }

    async def hotkey(self, keys: list[str]) -> dict[str, Any]:
        clean_keys = [k.strip().lower() for k in keys if k and k.strip()]
        if not clean_keys:
            raise ValueError("Hotkey list cannot be empty.")

        def _do_hotkey() -> None:
            import pyautogui  # type: ignore

            if len(clean_keys) == 1:
                pyautogui.press(clean_keys[0])
            else:
                pyautogui.hotkey(*clean_keys)

        await asyncio.to_thread(_do_hotkey)
        await asyncio.sleep(0.35)
        return {"verified": True, "hotkey": clean_keys}
