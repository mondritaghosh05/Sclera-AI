"""ComputerControlModule: universal, site-agnostic browser control module."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.config import Settings
from backend.core.event_bus import EventBus
from backend.core.memory import MemoryManager
from backend.core.safety import SafetyManager
from backend.core.tool_registry import ToolRegistry
from backend.modules.computer_control.actions.app_launcher import launch_app_or_fallback
from backend.modules.computer_control.actions.browser import (
    BrowserChoice,
    BrowserSessionManager,
)
from backend.modules.computer_control.actions.desktop import DesktopController
from backend.modules.computer_control.actions.shell import (
    LocalFileManager,
    resolve_user_path,
)
from backend.modules.computer_control.agent_loop import ComputerAgentLoop
from backend.modules.computer_control.safety import (
    classify_desktop_safety,
    classify_file_safety,
    is_blocked_financial_app,
)


class ObserveInput(BaseModel):
    pass


class NavigateInput(BaseModel):
    url: str = Field(description="Full URL (https://...) or search query to open.")
    browser: BrowserChoice = Field(
        default="default",
        description="Leave 'default' to use the active Edge window/tabs; only set 'chrome' or 'brave' if explicitly requested.",
    )


class ClickInput(BaseModel):
    target_id_or_text: str = Field(
        default="",
        description="Numbered element ID (e.g. '12') or visible text/ARIA label.",
    )
    click_type: Literal["single", "double", "right"] = Field(
        default="single",
        description="Click type: 'single', 'double' (for Sheets/Calendar), or 'right'.",
    )
    x: int | None = Field(default=None, description="Optional viewport X coordinate fallback.")
    y: int | None = Field(default=None, description="Optional viewport Y coordinate fallback.")


class TypeInput(BaseModel):
    target_id_or_text: str = Field(
        default="",
        description="Element ID or label to focus before typing (leave empty if already focused).",
    )
    text: str = Field(description="Text to type into the focused element or cell.")
    clear_first: bool = Field(default=True, description="Clear existing value before typing.")
    press_enter: bool = Field(default=False, description="Press Enter after typing.")


class PressKeyInput(BaseModel):
    keys: str = Field(description="Key or shortcut, e.g. 'Enter', 'Tab', 'Escape', 'ArrowDown', 'Control+s'.")


class ScrollInput(BaseModel):
    direction: Literal["up", "down", "left", "right"] = Field(default="down")
    amount: int = Field(default=600, ge=50, le=3000)


class SelectInput(BaseModel):
    target_id_or_text: str = Field(description="Dropdown element ID or label.")
    option_text: str = Field(description="Visible option text to select.")


class TabInput(BaseModel):
    action: Literal["new", "close", "next", "prev", "switch"]
    target: str | None = Field(
        default=None,
        description="URL for 'new', or tab index/title/URL substring for 'switch'.",
    )


class DownloadInput(BaseModel):
    target_id_or_text: str = Field(description="Download link/button ID or label.")


class ConfirmPendingInput(BaseModel):
    confirmation_id: str | None = Field(
        default=None,
        description="Pending confirmation ID (optional if only one is pending).",
    )
    approved: bool = Field(description="True if user confirmed, False if declined.")


class AppOpenInput(BaseModel):
    app_name: str = Field(description="Application name (e.g. 'WhatsApp', 'Spotify', 'Notepad', 'VS Code').")


class DesktopObserveInput(BaseModel):
    pass


class DesktopClickInput(BaseModel):
    target_id_or_name: str = Field(description="Numbered control ID or visible control name.")
    double_click: bool = Field(default=False)


class DesktopTypeInput(BaseModel):
    target_id_or_name: str = Field(default="", description="Control ID, name, or 'search' (uses Ctrl+F in WinUI apps).")
    text: str = Field(description="Text to type via clipboard paste.")
    app_name: str = Field(default="", description="Expected target app window (e.g. 'WhatsApp') for foreground guard.")
    press_enter: bool = Field(default=False, description="Use True for search boxes; for chat messages leave False and call desktop_send_message.")


class DesktopSendMessageInput(BaseModel):
    recipient_or_context: str = Field(default="", description="Recipient or chat name for confirmation read-back.")
    message_preview: str = Field(default="", description="Draft message text to read back before sending.")
    app_name: str = Field(default="", description="Target app window (e.g. 'WhatsApp').")


class DesktopHotkeyInput(BaseModel):
    keys: list[str] = Field(description="List of keys, e.g. ['ctrl', 'f'] or ['enter'].")


class FileListInput(BaseModel):
    path: str = Field(default="Documents", description="Folder path or user dir ('Documents', 'Downloads', 'Desktop').")
    open_in_explorer: bool = Field(default=False)


class FileCreateFolderInput(BaseModel):
    path: str = Field(description="Folder path to create (relative paths resolve inside Documents/user dir).")
    open_in_explorer: bool = Field(default=False)


class FileCopyInput(BaseModel):
    source: str = Field(description="Source file or folder path.")
    destination: str = Field(description="Destination file or folder path.")


class FileMoveInput(BaseModel):
    source: str = Field(description="Source file or folder path.")
    destination: str = Field(description="Destination path or new name.")


class ReadDocumentInput(BaseModel):
    file_path: str = Field(default="", description="Path to .pdf, .txt, .md, or .docx file (defaults to last opened file if empty).")
    search_query: str | None = Field(default=None, description="Optional keyword/phrase to search inside the document.")
    start_page: int = Field(default=1, ge=1, description="Starting 1-based page for PDFs.")
    end_page: int = Field(default=10, ge=1, description="Ending 1-based page for PDFs.")


class ComputerControlModule:
    """Module contract implementation for universal web control."""

    id = "computer_control"
    version = "0.1.0"
    description = "Universal, site-agnostic browser control with Observe-Reason-Act-Verify loop."
    permissions = ("browser_automation",)
    ui_slots = ("action_log", "confirm_dialog")
    modes_enabled = ("learn", "assist")

    def __init__(
        self,
        *,
        settings: Settings,
        event_bus: EventBus,
        safety: SafetyManager,
        memory: MemoryManager | None = None,
    ) -> None:
        self.browser = BrowserSessionManager(cdp_url=settings.chrome_cdp_url)
        self.desktop = DesktopController()
        self.files = LocalFileManager()
        self.memory = memory
        self.agent_loop = ComputerAgentLoop(
            browser=self.browser,
            event_bus=event_bus,
            safety=safety,
        )
        self.event_bus = event_bus
        self.safety = safety
        event_bus.subscribe("voice.interrupted", self._on_voice_interrupted)

    async def _on_voice_interrupted(self, event: Any) -> None:
        if event.payload.get("cancel_actions"):
            self.agent_loop.confirmations.clear()

    def register_tools(self, registry: ToolRegistry) -> None:
        common = dict(
            module_id=self.id,
            modes_enabled=self.modes_enabled,
            non_blocking=True,
        )

        registry.register(
            name="browser_observe",
            description="Observe the active webpage: returns URL, title, open tabs, and numbered interactive elements.",
            handler=self._observe,
            input_model=ObserveInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_navigate",
            description=(
                "Navigate the CURRENT active tab to a URL or search query. Do NOT call this again if the "
                "target website is already open in the active tab; use browser_type or browser_click instead. "
                "Use browser_tab(action='new', target=url) only when asked to open a NEW tab."
            ),
            handler=self._navigate,
            input_model=NavigateInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_click",
            description="Click, double-click, or right-click any interactive element by [id], label, or (x, y) coordinates.",
            handler=self._click,
            input_model=ClickInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_type",
            description="Focus an input, cell, or editor and type text naturally, optionally pressing Enter.",
            handler=self._type,
            input_model=TypeInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_press_key",
            description="Press a keyboard key or shortcut (Enter, Tab, Escape, ArrowDown, Control+s, etc.).",
            handler=self._press_key,
            input_model=PressKeyInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_scroll",
            description="Scroll the active page up, down, left, or right and re-observe.",
            handler=self._scroll,
            input_model=ScrollInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_select",
            description="Select an option from a dropdown or combobox and re-observe.",
            handler=self._select,
            input_model=SelectInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_tab",
            description="Open ('new' with optional target URL), close ('close'), cycle ('next'/'prev'), or switch ('switch') browser tabs.",
            handler=self._tab,
            input_model=TabInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="browser_download",
            description="Click a download link/button and save the file (requires user confirmation).",
            handler=self._download,
            input_model=DownloadInput,
            side_effects=True,
            safety_tier="auto",  # agent_loop enforces VOICE_CONFIRM & confirmation flow
            **common,
        )
        registry.register(
            name="confirm_pending_action",
            description="Execute or cancel a pending VOICE_CONFIRM browser, desktop, or file action after the user says yes or no.",
            handler=self._confirm_pending,
            input_model=ConfirmPendingInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="app_open",
            description="Open a Windows desktop app if installed locally, or automatically fall back to its official web app in the browser.",
            handler=self._app_open,
            input_model=AppOpenInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="desktop_observe",
            description="Inspect the active Windows desktop window and return numbered UI Automation controls.",
            handler=self._desktop_observe,
            input_model=DesktopObserveInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="desktop_click",
            description="Click or double-click a desktop UI control by [id] or visible name.",
            handler=self._desktop_click,
            input_model=DesktopClickInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="desktop_type",
            description="Type text into a desktop app control or search box via reliable clipboard paste (AUTO tier; use desktop_send_message to actually send a chat message).",
            handler=self._desktop_type,
            input_model=DesktopTypeInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="desktop_send_message",
            description="Send the drafted message in the active desktop chat (VOICE_CONFIRM: reads back recipient and message once before pressing Enter).",
            handler=self._desktop_send_message,
            input_model=DesktopSendMessageInput,
            side_effects=True,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="desktop_hotkey",
            description="Send a keyboard shortcut to the active desktop app (e.g. ['ctrl', 'f'], ['enter']).",
            handler=self._desktop_hotkey,
            input_model=DesktopHotkeyInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="file_list",
            description="List files and folders in a user directory (Documents, Downloads, Desktop, or full path).",
            handler=self._file_list,
            input_model=FileListInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="file_create_folder",
            description="Create a new folder in a user directory.",
            handler=self._file_create_folder,
            input_model=FileCreateFolderInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="file_copy",
            description="Copy a file or folder (asks confirmation if overwriting an existing destination).",
            handler=self._file_copy,
            input_model=FileCopyInput,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="file_move_or_rename",
            description="Move or rename a local file or folder (always requires user confirmation).",
            handler=self._file_move_or_rename,
            input_model=FileMoveInput,
            side_effects=True,
            safety_tier="auto",
            **common,
        )
        registry.register(
            name="read_document",
            description="Read and extract real text from a local .pdf, .txt, .md, or .docx file (with optional search_query and page range).",
            handler=self._read_document,
            input_model=ReadDocumentInput,
            safety_tier="auto",
            **common,
        )

    async def _observe(self) -> dict[str, Any]:
        return await self.browser.settle_and_observe()

    async def _navigate(self, url: str, browser: BrowserChoice = "default") -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_navigate",
            summary=f"Navigate to {url}",
            action_fn=lambda: self.browser.navigate(url, browser_choice=browser),
            args={"url": url, "browser": browser},
        )

    async def _click(
        self,
        target_id_or_text: str = "",
        click_type: Literal["single", "double", "right"] = "single",
        x: int | None = None,
        y: int | None = None,
    ) -> dict[str, Any]:
        desc = target_id_or_text or f"({x}, {y})"
        return await self.agent_loop.run_step(
            tool_name="browser_click",
            summary=f"{click_type.capitalize()} click {desc}",
            action_fn=lambda: self.browser.click(
                target_id_or_text,
                click_type=click_type,
                x=x,
                y=y,
            ),
            target_id_or_text=target_id_or_text,
            args={
                "target_id_or_text": target_id_or_text,
                "click_type": click_type,
                "x": x,
                "y": y,
            },
        )

    async def _type(
        self,
        target_id_or_text: str = "",
        text: str = "",
        clear_first: bool = True,
        press_enter: bool = False,
    ) -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_type",
            summary=f"Type into {target_id_or_text or 'focused element'}",
            action_fn=lambda: self.browser.type_text(
                target_id_or_text,
                text,
                clear_first=clear_first,
                press_enter=press_enter,
            ),
            target_id_or_text=target_id_or_text,
            press_enter=press_enter,
            args={
                "target_id_or_text": target_id_or_text,
                "clear_first": clear_first,
                "press_enter": press_enter,
            },
        )

    async def _press_key(self, keys: str) -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_press_key",
            summary=f"Press {keys}",
            action_fn=lambda: self.browser.press_key(keys),
            args={"keys": keys},
        )

    async def _scroll(
        self,
        direction: Literal["up", "down", "left", "right"] = "down",
        amount: int = 600,
    ) -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_scroll",
            summary=f"Scroll {direction} ({amount}px)",
            action_fn=lambda: self.browser.scroll(direction=direction, amount=amount),
            args={"direction": direction, "amount": amount},
        )

    async def _select(self, target_id_or_text: str, option_text: str) -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_select",
            summary=f"Select '{option_text}' in {target_id_or_text}",
            action_fn=lambda: self.browser.select_option(target_id_or_text, option_text),
            target_id_or_text=target_id_or_text,
            args={"target_id_or_text": target_id_or_text, "option_text": option_text},
        )

    async def _tab(
        self,
        action: Literal["new", "close", "next", "prev", "switch"],
        target: str | None = None,
    ) -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_tab",
            summary=f"Tab {action}" + (f" ({target})" if target else ""),
            action_fn=lambda: self.browser.manage_tab(action, target=target),
            args={"action": action, "target": target},
        )

    async def _download(self, target_id_or_text: str) -> dict[str, Any]:
        return await self.agent_loop.run_step(
            tool_name="browser_download",
            summary=f"Download '{target_id_or_text}'",
            action_fn=lambda: self.browser.download(target_id_or_text),
            target_id_or_text=target_id_or_text,
            args={"target_id_or_text": target_id_or_text},
        )

    async def _confirm_pending(
        self,
        confirmation_id: str | None = None,
        approved: bool = False,
    ) -> dict[str, Any]:
        return await self.agent_loop.resolve_confirmation(
            confirmation_id=confirmation_id,
            approved=approved,
        )

    async def _app_open(self, app_name: str) -> dict[str, Any]:
        blocked, reason = is_blocked_financial_app(app_name)
        tier = "manual_only" if blocked else "auto"
        return await self.agent_loop.run_guarded_step(
            tool_name="app_open",
            summary=f"Open {app_name}",
            tier=tier,
            reason=reason,
            action_fn=lambda: launch_app_or_fallback(
                app_name, browser=self.browser, desktop=self.desktop
            ),
            args={"app_name": app_name},
        )

    async def _desktop_observe(self) -> dict[str, Any]:
        return await self.desktop.observe()

    async def _desktop_click(
        self, target_id_or_name: str, double_click: bool = False
    ) -> dict[str, Any]:
        el, _ = self.desktop.find_cached_control(target_id_or_name)
        meta = self.desktop._last_meta
        tier, reason = classify_desktop_safety(
            tool_name="desktop_click",
            window_title=meta.get("title", ""),
            process_name=meta.get("process_name", ""),
            target_name=(el.name if el else target_id_or_name),
            is_password=bool(el.is_password) if el else False,
        )

        async def _act() -> dict[str, Any]:
            res = await self.desktop.click(target_id_or_name, double_click=double_click)
            obs = await self.desktop.observe(include_screenshot_on_empty=False)
            return {**res, **obs}

        return await self.agent_loop.run_guarded_step(
            tool_name="desktop_click",
            summary=f"Click '{target_id_or_name}' in desktop app",
            tier=tier,
            reason=reason,
            action_fn=_act,
            args={"target_id_or_name": target_id_or_name, "double_click": double_click},
        )

    async def _desktop_type(
        self,
        target_id_or_name: str = "",
        text: str = "",
        app_name: str = "",
        press_enter: bool = False,
    ) -> dict[str, Any]:
        el, _ = (
            self.desktop.find_cached_control(target_id_or_name)
            if target_id_or_name
            else (None, None)
        )
        meta = self.desktop._last_meta
        tier, reason = classify_desktop_safety(
            tool_name="desktop_type",
            window_title=meta.get("title", ""),
            process_name=meta.get("process_name", ""),
            target_name=(el.name if el else target_id_or_name),
            is_password=bool(el.is_password) if el else False,
            press_enter=press_enter,
        )

        async def _act() -> dict[str, Any]:
            res = await self.desktop.type_text(
                target_id_or_name,
                text,
                app_name=app_name,
                press_enter=press_enter,
            )
            obs = await self.desktop.observe(include_screenshot_on_empty=False)
            return {**obs, **res}

        return await self.agent_loop.run_guarded_step(
            tool_name="desktop_type",
            summary=f"Type into {target_id_or_name or 'desktop control'}",
            tier=tier,
            reason=reason,
            action_fn=_act,
            args={"target_id_or_name": target_id_or_name, "app_name": app_name, "press_enter": press_enter},
        )

    async def _desktop_send_message(
        self,
        recipient_or_context: str = "",
        message_preview: str = "",
        app_name: str = "",
    ) -> dict[str, Any]:
        meta = self.desktop._last_meta
        preview = f"{recipient_or_context}: '{message_preview}'" if message_preview else recipient_or_context
        tier, reason = classify_desktop_safety(
            tool_name="desktop_send_message",
            window_title=meta.get("title", "") or app_name,
            process_name=meta.get("process_name", ""),
            target_name=preview,
        )
        return await self.agent_loop.run_guarded_step(
            tool_name="desktop_send_message",
            summary=f"Send message ({preview or 'active chat'})",
            tier=tier,
            reason=reason,
            action_fn=lambda: self.desktop.send_message(
                app_name=app_name,
                recipient_or_context=recipient_or_context,
            ),
            args={"recipient_or_context": recipient_or_context, "app_name": app_name},
        )

    async def _desktop_hotkey(self, keys: list[str]) -> dict[str, Any]:
        return await self.agent_loop.run_guarded_step(
            tool_name="desktop_hotkey",
            summary=f"Hotkey {'+'.join(keys)}",
            tier="auto",
            reason="",
            action_fn=lambda: self.desktop.hotkey(keys),
            args={"keys": keys},
        )

    async def _file_list(
        self, path: str = "Documents", open_in_explorer: bool = False
    ) -> dict[str, Any]:
        return await self.agent_loop.run_guarded_step(
            tool_name="file_list",
            summary=f"List {path}",
            tier="auto",
            reason="",
            action_fn=lambda: self.files.list_dir(path, open_in_explorer=open_in_explorer),
            args={"path": path},
        )

    async def _file_create_folder(
        self, path: str, open_in_explorer: bool = False
    ) -> dict[str, Any]:
        return await self.agent_loop.run_guarded_step(
            tool_name="file_create_folder",
            summary=f"Create folder {path}",
            tier="auto",
            reason="",
            action_fn=lambda: self.files.create_folder(
                path, open_in_explorer=open_in_explorer
            ),
            args={"path": path},
        )

    async def _file_copy(self, source: str, destination: str) -> dict[str, Any]:
        dst_path = resolve_user_path(destination)
        src_path = resolve_user_path(source)
        if dst_path.exists() and dst_path.is_dir():
            dst_exists = (dst_path / src_path.name).exists()
        else:
            dst_exists = dst_path.exists()
        tier, reason = classify_file_safety(
            operation="copy",
            source=source,
            destination=destination,
            destination_exists=dst_exists,
        )
        return await self.agent_loop.run_guarded_step(
            tool_name="file_copy",
            summary=f"Copy {source} -> {destination}",
            tier=tier,
            reason=reason,
            action_fn=lambda: self.files.copy_file(source, destination),
            args={"source": source, "destination": destination},
        )

    async def _file_move_or_rename(
        self, source: str, destination: str
    ) -> dict[str, Any]:
        tier, reason = classify_file_safety(
            operation="move_or_rename",
            source=source,
            destination=destination,
        )
        return await self.agent_loop.run_guarded_step(
            tool_name="file_move_or_rename",
            summary=f"Move/rename {source} -> {destination}",
            tier=tier,
            reason=reason,
            action_fn=lambda: self.files.move_or_rename(source, destination),
            args={"source": source, "destination": destination},
        )

    async def _read_document(
        self,
        file_path: str = "",
        search_query: str | None = None,
        start_page: int = 1,
        end_page: int = 10,
    ) -> dict[str, Any]:
        target = file_path.strip()
        if not target and self.memory is not None:
            target = str(self.memory.working.get("last_opened_file_path") or "")
        if not target:
            return {
                "verified": False,
                "actual_state": "no_file_specified",
                "error": "No file_path provided and no recent file in session memory.",
            }

        async def _act() -> dict[str, Any]:
            res = await self.files.read_document(
                target,
                search_query=search_query,
                start_page=start_page,
                end_page=end_page,
            )
            if self.memory is not None and res.get("file_path"):
                self.memory.working.set(
                    "last_opened_file_path", res["file_path"], ttl_seconds=7200
                )
            return res

        return await self.agent_loop.run_guarded_step(
            tool_name="read_document",
            summary=f"Read document {target}",
            tier="auto",
            reason="",
            action_fn=_act,
            args={"file_path": target, "search_query": search_query},
        )

    async def close(self) -> None:
        await self.browser.close()
