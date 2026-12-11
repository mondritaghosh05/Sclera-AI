"""Smart Windows app discovery (Get-StartApps UWP/Store, Start Menu, Registry, PATH, Processes) + browser fallback."""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.modules.computer_control.safety import is_blocked_financial_app

logger = logging.getLogger("sclera.computer_control.app_launcher")

_START_APPS_CACHE: list[dict[str, str]] | None = None


@dataclass(slots=True, frozen=True)
class KnownAppSpec:
    aliases: tuple[str, ...]
    exe_names: tuple[str, ...]
    web_url: str | None = None


KNOWN_APPS: tuple[KnownAppSpec, ...] = (
    KnownAppSpec(("whatsapp",), ("WhatsApp.exe",), "https://web.whatsapp.com"),
    KnownAppSpec(("spotify",), ("Spotify.exe",), "https://open.spotify.com"),
    KnownAppSpec(("telegram",), ("Telegram.exe",), "https://web.telegram.org"),
    KnownAppSpec(("discord",), ("Discord.exe", "Update.exe"), "https://discord.com/app"),
    KnownAppSpec(("vs code", "vscode", "visual studio code", "code"), ("Code.exe",), "https://vscode.dev"),
    KnownAppSpec(("notion",), ("Notion.exe",), "https://www.notion.so"),
    KnownAppSpec(("notepad",), ("notepad.exe",), None),
    KnownAppSpec(("calculator", "calc"), ("calc.exe",), None),
    KnownAppSpec(("file explorer", "explorer"), ("explorer.exe",), None),
    KnownAppSpec(("word", "microsoft word"), ("WINWORD.EXE",), "https://www.office.com/launch/word"),
    KnownAppSpec(("excel", "microsoft excel"), ("EXCEL.EXE",), "https://www.office.com/launch/excel"),
    KnownAppSpec(("youtube",), (), "https://www.youtube.com"),
    KnownAppSpec(("gmail",), (), "https://mail.google.com"),
    KnownAppSpec(("google calendar", "calendar"), (), "https://calendar.google.com"),
    KnownAppSpec(("google sheets", "sheets"), (), "https://docs.google.com/spreadsheets"),
    KnownAppSpec(("google drive", "drive"), (), "https://drive.google.com"),
)


def _match_known_app(app_name: str) -> KnownAppSpec | None:
    low = app_name.strip().lower()
    for spec in KNOWN_APPS:
        if any(alias == low or alias in low for alias in spec.aliases):
            return spec
    return None


def get_start_apps(refresh: bool = False) -> list[dict[str, str]]:
    """Query Windows Start Apps (Win32 + Microsoft Store/UWP AppIDs) via PowerShell."""
    global _START_APPS_CACHE
    if os.name != "nt":
        return []
    if _START_APPS_CACHE is not None and not refresh:
        return _START_APPS_CACHE

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            raw = json.loads(proc.stdout)
            if isinstance(raw, dict):
                raw = [raw]
            parsed = [
                {
                    "name": str(item.get("Name", "")).strip(),
                    "app_id": str(item.get("AppID", "")).strip(),
                }
                for item in raw
                if item.get("Name") and item.get("AppID")
            ]
            _START_APPS_CACHE = parsed
            return parsed
    except Exception as exc:
        logger.debug("Get-StartApps query failed: %s", exc)
    return _START_APPS_CACHE or []


def _find_start_app(app_name: str, refresh: bool = False) -> dict[str, str] | None:
    low = app_name.strip().lower()
    if not low:
        return None
    apps = get_start_apps(refresh=refresh)
    # Exact match first, then prefix/substring match
    for item in apps:
        if item["name"].lower() == low:
            return item
    for item in apps:
        if low in item["name"].lower():
            return item
    return None


def _find_running_process(exe_candidates: tuple[str, ...], app_name: str) -> str | None:
    try:
        import psutil  # type: ignore

        low_name = app_name.strip().lower()
        low_exes = {e.lower() for e in exe_candidates}
        for proc in psutil.process_iter(["name", "exe"]):
            pname = (proc.info.get("name") or "").lower()
            if pname in low_exes or (low_name and low_name in pname):
                return proc.info.get("exe") or proc.info.get("name")
    except Exception:
        pass
    return None


def _find_in_registry_app_paths(exe_candidates: tuple[str, ...]) -> str | None:
    if os.name != "nt" or not exe_candidates:
        return None
    import winreg  # type: ignore

    roots = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
    subkey_base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for root in roots:
        for exe in exe_candidates:
            try:
                with winreg.OpenKey(root, f"{subkey_base}\\{exe}") as key:
                    val, _ = winreg.QueryValueEx(key, None)
                    if val and Path(str(val).strip('"')).exists():
                        return str(val).strip('"')
            except OSError:
                continue
    return None


def _find_start_menu_shortcut(app_name: str) -> str | None:
    if os.name != "nt":
        return None
    low = app_name.strip().lower()
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    for root in roots:
        try:
            if not root.exists():
                continue
            for lnk in root.rglob("*.lnk"):
                if low in lnk.stem.lower():
                    return str(lnk)
        except OSError:
            continue
    return None


def _focus_window_by_name(app_name: str) -> bool:
    """Attempt to bring an open window matching app_name to the foreground."""
    if os.name != "nt":
        return False
    try:
        from pywinauto import Desktop  # type: ignore

        low = app_name.strip().lower()
        for win in Desktop(backend="uia").windows():
            try:
                title = (win.window_text() or "").lower()
                if low and low in title:
                    hwnd = win.handle
                    ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def discover_windows_app(app_name: str, refresh: bool = False) -> dict[str, Any]:
    """Discover whether an app is installed locally on Windows (UWP/Store + Win32)."""
    spec = _match_known_app(app_name)
    exe_candidates = spec.exe_names if spec else (f"{app_name.strip()}.exe",)
    web_url = spec.web_url if spec else None

    # 1. Check Microsoft Store / Start Apps (handles WhatsApp, Spotify, etc. UWP/MSIX)
    start_app = _find_start_app(app_name, refresh=refresh)
    if start_app:
        return {
            "installed": True,
            "launch_target": start_app["app_id"],
            "display_name": start_app["name"],
            "source": "start_apps_uwp",
            "web_url": web_url,
        }

    # 2. Check running processes
    running = _find_running_process(exe_candidates, app_name)
    if running:
        return {
            "installed": True,
            "launch_target": running,
            "source": "running_process",
            "web_url": web_url,
        }

    # 3. Check PATH
    for exe in exe_candidates:
        which_path = shutil.which(exe)
        if which_path:
            return {
                "installed": True,
                "launch_target": which_path,
                "source": "path",
                "web_url": web_url,
            }

    # 4. Check Windows Registry App Paths
    reg_path = _find_in_registry_app_paths(exe_candidates)
    if reg_path:
        return {
            "installed": True,
            "launch_target": reg_path,
            "source": "registry",
            "web_url": web_url,
        }

    # 5. Check Start Menu .lnk shortcuts
    lnk_path = _find_start_menu_shortcut(app_name)
    if lnk_path:
        return {
            "installed": True,
            "launch_target": lnk_path,
            "source": "start_menu",
            "web_url": web_url,
        }

    return {"installed": False, "launch_target": None, "source": None, "web_url": web_url}


_BROWSER_ALIASES: dict[str, str] = {
    "edge": "edge",
    "microsoft edge": "edge",
    "msedge": "edge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "brave": "brave",
    "brave browser": "brave",
}


async def launch_app_or_fallback(
    app_name: str,
    *,
    browser: Any,
    desktop: Any,
) -> dict[str, Any]:
    """Launch a local Windows/Store app if installed, or fall back to its web app."""
    blocked, reason = is_blocked_financial_app(app_name)
    if blocked:
        return {
            "verified": False,
            "status": "manual_only",
            "actual_state": "blocked_financial_app",
            "error": reason,
        }

    # Route browser launch requests directly through PlaywrightBrowserManager
    low_app = app_name.strip().lower()
    if low_app in _BROWSER_ALIASES:
        choice = _BROWSER_ALIASES[low_app]
        await browser.ensure_page(browser_choice=choice)
        obs = await browser.settle_and_observe()
        return {
            "verified": True,
            "status": "ok",
            "mode": "browser",
            "app_name": app_name,
            "actual_state": f"Browser ({choice}) ready at {obs.get('url')}",
            "error": None,
            **obs,
        }

    discovery = await asyncio.to_thread(discover_windows_app, app_name)
    if discovery["installed"] and discovery["launch_target"]:
        target = discovery["launch_target"]
        source = discovery["source"]
        logger.info("Launching native Windows app '%s' via %s (%s)", app_name, source, target)

        def _launch() -> None:
            if source == "start_apps_uwp":
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"])
            elif os.name == "nt":
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([target])

        await asyncio.to_thread(_launch)

        # Wait up to 4 seconds for window to appear and bring to foreground
        focused = False
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            focused = await asyncio.to_thread(_focus_window_by_name, app_name)
            if focused:
                break

        obs = await desktop.observe()
        return {
            "verified": True,
            "status": "ok",
            "mode": "desktop",
            "app_name": discovery.get("display_name") or app_name,
            "source": source,
            "focused": focused,
            "actual_state": f"Opened desktop app ({obs.get('window_title') or app_name})",
            "error": None,
            **obs,
        }

    if discovery["web_url"]:
        logger.info("'%s' not installed locally; falling back to browser: %s", app_name, discovery["web_url"])
        await browser.navigate(discovery["web_url"])
        obs = await browser.settle_and_observe()
        return {
            "verified": True,
            "status": "ok",
            "mode": "browser_fallback",
            "app_name": app_name,
            "fallback_url": discovery["web_url"],
            "actual_state": f"Opened web fallback {obs.get('url')}",
            "error": None,
            **obs,
        }

    err = f"'{app_name}' was not found locally on Windows and has no known web fallback URL."
    return {
        "verified": False,
        "status": "not_found",
        "actual_state": "app_not_installed",
        "error": err,
    }
