"""Universal, site-agnostic Playwright browser controller."""

from __future__ import annotations

import asyncio
import logging
import os
import urllib.request
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote_plus

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from backend.modules.computer_control.perception.grounding import (
    ClickType,
    click_at_coordinates,
    detect_canvas_heavy_page,
)
from backend.modules.computer_control.perception.screenshot import capture_720p_jpeg
from backend.modules.computer_control.perception.ui_tree import (
    ObservedElement,
    extract_interactive_elements,
    format_observation_for_model,
)

logger = logging.getLogger("sclera.computer_control.browser")

PROFILE_DIR = Path(__file__).resolve().parents[4] / ".browser_profile"
DOWNLOADS_DIR = PROFILE_DIR / "downloads"
BrowserChoice = Literal["default", "edge", "chrome", "brave"]


def _is_cdp_available(cdp_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def _find_brave_executable() -> str | None:
    candidates = [
        Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
        Path(r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


class BrowserSessionManager:
    """Manages a persistent Playwright browser (or CDP-attached Edge/Chrome) across turns."""

    def __init__(self, cdp_url: str = "") -> None:
        self.cdp_url = cdp_url.strip()
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._active_page: Page | None = None
        self._is_cdp_attached: bool = False
        self._active_browser_choice: BrowserChoice = "default"
        self._last_elements: list[ObservedElement] = []
        self._lock = asyncio.Lock()

    def _cleanup_stale_locks(self) -> None:
        """Remove stale Chromium SingletonLock files if a previous browser crashed."""
        for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            lock_path = PROFILE_DIR / name
            if lock_path.exists():
                try:
                    lock_path.unlink()
                except OSError:
                    pass

    def _on_context_closed(self, *_args: Any) -> None:
        logger.info("Playwright BrowserContext closed; resetting state for clean relaunch.")
        self._context = None
        self._browser = None
        self._active_page = None
        self._is_cdp_attached = False

    def _is_sclera_ui_page(self, page: Page) -> bool:
        url = (page.url or "").lower()
        return "localhost:5173" in url or "127.0.0.1:5173" in url

    async def _launch_context(self, browser_choice: BrowserChoice = "default") -> BrowserContext:
        if self._playwright is None:
            self._playwright = await async_playwright().start()

        cdp_target = self.cdp_url or "http://127.0.0.1:9222"
        if browser_choice in ("default", "edge") and await asyncio.to_thread(_is_cdp_available, cdp_target):
            logger.info("Attaching to existing Microsoft Edge session via CDP: %s", cdp_target)
            self._browser = await self._playwright.chromium.connect_over_cdp(cdp_target)
            contexts = self._browser.contexts
            ctx = contexts[0] if contexts else await self._browser.new_context()
            self._is_cdp_attached = True
            self._active_browser_choice = browser_choice
            ctx.on("close", self._on_context_closed)
            self._context = ctx
            return ctx

        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
        self._cleanup_stale_locks()
        self._is_cdp_attached = False

        base_kwargs: dict[str, Any] = {
            "user_data_dir": str(PROFILE_DIR),
            "headless": False,
            "accept_downloads": True,
            "downloads_path": str(DOWNLOADS_DIR),
            "viewport": {"width": 1280, "height": 800},
            "ignore_default_args": ["--enable-automation", "--no-sandbox"],
            "args": ["--disable-infobars"],
        }

        ctx = None
        if browser_choice == "brave":
            brave_exe = _find_brave_executable()
            if brave_exe:
                ctx = await self._playwright.chromium.launch_persistent_context(
                    executable_path=brave_exe, **base_kwargs
                )
        elif browser_choice == "chrome":
            try:
                ctx = await self._playwright.chromium.launch_persistent_context(
                    channel="chrome", **base_kwargs
                )
            except Exception as exc:
                logger.warning("Chrome launch failed (%s); falling back to Edge.", exc)

        if ctx is None:
            for channel in ("msedge", "chrome", None):
                try:
                    logger.info(
                        "Launching persistent browser (channel=%s) at %s",
                        channel or "chromium",
                        PROFILE_DIR,
                    )
                    kw = dict(base_kwargs)
                    if channel is not None:
                        kw["channel"] = channel
                    ctx = await self._playwright.chromium.launch_persistent_context(**kw)
                    break
                except Exception as exc:
                    logger.warning("Launch with channel=%s failed (%s); trying next.", channel, exc)

        if ctx is None:
            raise RuntimeError("Failed to launch Edge, Chrome, or Chromium browser context.")

        self._active_browser_choice = browser_choice
        ctx.on("close", self._on_context_closed)
        self._context = ctx
        return ctx

    async def ensure_page(self, browser_choice: BrowserChoice = "default") -> Page:
        """Lazily start/attach Playwright and return a live active Page (never overwriting Sclera UI)."""
        async with self._lock:
            if (
                browser_choice != "default"
                and browser_choice != self._active_browser_choice
                and self._context is not None
                and not self._is_cdp_attached
            ):
                try:
                    await self._context.close()
                except Exception:
                    pass
                self._context = None
                self._active_page = None

            if self._active_page is not None and not self._active_page.is_closed():
                if not self._is_sclera_ui_page(self._active_page):
                    return self._active_page

            if self._context is None:
                await self._launch_context(browser_choice=browser_choice)

            assert self._context is not None
            try:
                pages = [p for p in self._context.pages if not p.is_closed()]
                non_ui_pages = [p for p in pages if not self._is_sclera_ui_page(p)]
                if self._active_page is None or self._active_page.is_closed() or self._active_page not in pages or self._is_sclera_ui_page(self._active_page):
                    self._active_page = non_ui_pages[-1] if non_ui_pages else await self._context.new_page()
                return self._active_page
            except Exception as exc:
                logger.warning("BrowserContext was closed (%s); relaunching browser.", exc)
                self._context = None
                self._browser = None
                self._active_page = None
                await self._launch_context(browser_choice=browser_choice)
                assert self._context is not None
                pages = [p for p in self._context.pages if not p.is_closed()]
                non_ui_pages = [p for p in pages if not self._is_sclera_ui_page(p)]
                self._active_page = non_ui_pages[-1] if non_ui_pages else await self._context.new_page()
                return self._active_page

    async def get_state(self) -> dict[str, Any]:
        """Return current open_tabs and active page metadata without side effects."""
        page = await self.ensure_page()
        tabs = await self.list_tabs()
        try:
            title = await page.title()
        except Exception:
            title = ""
        return {
            "url": page.url,
            "title": title,
            "open_tabs": tabs,
        }

    async def settle_and_observe(
        self,
        *,
        include_screenshot_if_canvas: bool = True,
        settle_timeout_ms: int = 2500,
    ) -> dict[str, Any]:
        """Wait briefly for DOM/network settle, then extract numbered interactive elements."""
        page = await self.ensure_page()
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=settle_timeout_ms)
        except Exception:
            pass
        await asyncio.sleep(0.35)

        url = page.url
        try:
            title = await page.title()
        except Exception:
            title = ""

        tabs = await self.list_tabs()
        elements = await extract_interactive_elements(page)
        self._last_elements = elements

        canvas_heavy = await detect_canvas_heavy_page(page)
        screenshot_data: dict[str, Any] | None = None
        if canvas_heavy and include_screenshot_if_canvas:
            try:
                screenshot_data = await capture_720p_jpeg(page)
            except Exception as exc:
                logger.warning("720p screenshot fallback failed: %s", exc)

        formatted = format_observation_for_model(
            url=url,
            title=title,
            tabs=tabs,
            elements=elements,
            canvas_heavy=canvas_heavy,
            screenshot_included=screenshot_data is not None,
        )
        return {
            "url": url,
            "title": title,
            "tab_count": len(tabs),
            "open_tabs": tabs,
            "element_count": len(elements),
            "canvas_heavy": canvas_heavy,
            "observation": formatted,
            "screenshot": screenshot_data,
        }

    async def list_tabs(self) -> list[dict[str, Any]]:
        if self._context is None:
            return []
        pages = [p for p in self._context.pages if not p.is_closed()]
        if self._active_page not in pages and pages:
            self._active_page = pages[-1]
        tabs: list[dict[str, Any]] = []
        for idx, p in enumerate(pages, 1):
            try:
                title = await p.title()
            except Exception:
                title = ""
            tabs.append(
                {
                    "index": idx,
                    "title": title,
                    "url": p.url,
                    "is_active": p == self._active_page,
                }
            )
        return tabs

    def find_cached_element(self, target_id_or_text: str) -> ObservedElement | None:
        """Resolve an element from the latest observation by numeric id or label text."""
        raw = str(target_id_or_text).strip()
        clean_id = raw.lstrip("[").rstrip("]")
        if clean_id.isdigit():
            idx = int(clean_id)
            for el in self._last_elements:
                if el.id == idx:
                    return el
        low = raw.lower()
        for el in self._last_elements:
            if low and low in el.label.lower():
                return el
        return None

    async def _resolve_locator(self, page: Page, target_id_or_text: str) -> Any:
        raw = str(target_id_or_text).strip()
        clean_id = raw.lstrip("[").rstrip("]")
        if clean_id.isdigit():
            loc = page.locator(f'[data-sclera-id="{clean_id}"]').first
            if await loc.count() > 0:
                return loc

        # Fallback to ARIA/text locators
        for candidate in (
            page.get_by_role("button", name=raw).first,
            page.get_by_role("link", name=raw).first,
            page.get_by_label(raw).first,
            page.get_by_placeholder(raw).first,
            page.get_by_text(raw, exact=False).first,
        ):
            try:
                if await candidate.count() > 0:
                    return candidate
            except Exception:
                continue
        return None

    async def navigate(
        self,
        url_or_query: str,
        *,
        browser_choice: BrowserChoice = "default",
    ) -> dict[str, Any]:
        page = await self.ensure_page(browser_choice=browser_choice)
        target = url_or_query.strip()
        if not target:
            raise ValueError("URL or search query cannot be empty.")

        if target.startswith(("http://", "https://")):
            url = target
        elif "." in target and " " not in target:
            url = f"https://{target}"
        else:
            url = f"https://duckduckgo.com/?q={quote_plus(target)}"

        await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        return {"navigated_to": page.url}

    async def click(
        self,
        target_id_or_text: str = "",
        *,
        click_type: ClickType = "single",
        x: int | None = None,
        y: int | None = None,
    ) -> dict[str, Any]:
        page = await self.ensure_page()
        if x is not None and y is not None and not target_id_or_text.strip():
            await click_at_coordinates(page, x, y, click_type=click_type)
            return {"clicked": f"({x}, {y})", "click_type": click_type}

        loc = await self._resolve_locator(page, target_id_or_text)
        if loc is not None:
            try:
                await loc.wait_for(state="visible", timeout=2000)
                await loc.scroll_into_view_if_needed(timeout=2000)
                if click_type == "double":
                    await loc.dblclick(timeout=2500)
                elif click_type == "right":
                    await loc.click(button="right", timeout=2500)
                else:
                    await loc.click(timeout=2500)
                return {"clicked": target_id_or_text, "click_type": click_type}
            except Exception as exc:
                # Fallback to clicking center of visible bounding box if intercepted by overlay
                try:
                    box = await loc.bounding_box(timeout=1500)
                    if box and box["width"] > 2 and box["height"] > 2:
                        cx = int(box["x"] + box["width"] / 2)
                        cy = int(box["y"] + box["height"] / 2)
                        await click_at_coordinates(page, cx, cy, click_type=click_type)
                        return {"clicked": f"{target_id_or_text} @ ({cx}, {cy})", "click_type": click_type}
                except Exception:
                    pass
                logger.debug("Locator click fallback failed for %s: %s", target_id_or_text, exc)

        # Coordinate fallback from cached element bounding box
        cached = self.find_cached_element(target_id_or_text)
        if cached is not None:
            await click_at_coordinates(page, cached.x, cached.y, click_type=click_type)
            return {"clicked": f"{target_id_or_text} @ ({cached.x}, {cached.y})", "click_type": click_type}

        if x is not None and y is not None:
            await click_at_coordinates(page, x, y, click_type=click_type)
            return {"clicked": f"({x}, {y})", "click_type": click_type}

        raise ValueError(f"Could not find interactive element '{target_id_or_text}'.")

    async def type_text(
        self,
        target_id_or_text: str,
        text: str,
        *,
        clear_first: bool = True,
        press_enter: bool = False,
    ) -> dict[str, Any]:
        page = await self.ensure_page()
        if target_id_or_text.strip():
            loc = await self._resolve_locator(page, target_id_or_text)
            if loc is not None:
                await loc.click(timeout=5000)
                if clear_first:
                    try:
                        await loc.fill("", timeout=3000)
                    except Exception:
                        await page.keyboard.press("Control+a")
                        await page.keyboard.press("Backspace")
            else:
                cached = self.find_cached_element(target_id_or_text)
                if cached is None:
                    raise ValueError(f"Could not find input element '{target_id_or_text}'.")
                await click_at_coordinates(page, cached.x, cached.y, click_type="single")
                if clear_first:
                    await page.keyboard.press("Control+a")
                    await page.keyboard.press("Backspace")
        await page.keyboard.type(text, delay=18)
        if press_enter:
            await page.keyboard.press("Enter")
        return {
            "typed_chars": len(text),
            "target": target_id_or_text or "focused_element",
            "press_enter": press_enter,
        }

    async def press_key(self, keys: str) -> dict[str, Any]:
        page = await self.ensure_page()
        await page.keyboard.press(keys.strip())
        return {"pressed": keys.strip()}

    async def scroll(
        self,
        direction: Literal["up", "down", "left", "right"] = "down",
        amount: int = 600,
    ) -> dict[str, Any]:
        page = await self.ensure_page()
        dx = amount if direction == "right" else (-amount if direction == "left" else 0)
        dy = amount if direction == "down" else (-amount if direction == "up" else 0)
        await page.mouse.wheel(dx, dy)
        return {"scrolled": direction, "amount": amount}

    async def select_option(
        self,
        target_id_or_text: str,
        option_text: str,
    ) -> dict[str, Any]:
        page = await self.ensure_page()
        loc = await self._resolve_locator(page, target_id_or_text)
        if loc is None:
            raise ValueError(f"Could not find dropdown '{target_id_or_text}'.")
        try:
            await loc.select_option(label=option_text, timeout=4000)
        except Exception:
            await loc.click(timeout=4000)
            opt = page.get_by_role("option", name=option_text).first
            if await opt.count() > 0:
                await opt.click(timeout=4000)
            else:
                await page.get_by_text(option_text, exact=False).first.click(timeout=4000)
        return {"selected": option_text, "target": target_id_or_text}

    async def manage_tab(
        self,
        action: Literal["new", "close", "next", "prev", "switch"],
        target: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure_page()
        assert self._context is not None
        pages = [p for p in self._context.pages if not p.is_closed()]

        if action == "new":
            new_page = await self._context.new_page()
            if target and target.strip():
                url = target.strip()
                if not url.startswith(("http://", "https://")) and "." in url and " " not in url:
                    url = f"https://{url}"
                await new_page.goto(url, wait_until="domcontentloaded", timeout=15000)
            self._active_page = new_page
            await new_page.bring_to_front()
            return {"tab_action": "new", "url": new_page.url, "tab_count": len(self._context.pages)}

        if not pages:
            return {"tab_action": action, "status": "no_open_tabs", "tab_count": 0}

        if self._active_page not in pages:
            self._active_page = pages[-1]
        cur_idx = pages.index(self._active_page)

        if action == "close":
            closing = pages[cur_idx]
            closed_url = closing.url
            await closing.close()
            remaining = [p for p in self._context.pages if not p.is_closed()]
            if len(remaining) == 0:
                # Close the entire browser context so the window actually disappears from screen
                try:
                    await self._context.close()
                except Exception:
                    pass
                self._context = None
                self._browser = None
                self._active_page = None
                return {
                    "tab_action": "close",
                    "closed_url": closed_url,
                    "remaining_tabs": 0,
                    "browser_closed": True,
                    "active_title": "",
                    "active_url": "",
                }

            next_idx = min(cur_idx, len(remaining) - 1)
            self._active_page = remaining[next_idx]
            await self._active_page.bring_to_front()
            try:
                active_title = await self._active_page.title()
            except Exception:
                active_title = ""
            return {
                "tab_action": "close",
                "closed_url": closed_url,
                "remaining_tabs": len(remaining),
                "browser_closed": False,
                "active_title": active_title,
                "active_url": self._active_page.url,
            }

        if action == "next":
            self._active_page = pages[(cur_idx + 1) % len(pages)]
        elif action == "prev":
            self._active_page = pages[(cur_idx - 1) % len(pages)]
        elif action == "switch" and target:
            t_str = target.strip()
            if t_str.isdigit():
                idx = max(0, min(len(pages) - 1, int(t_str) - 1))
                self._active_page = pages[idx]
            else:
                low = t_str.lower()
                for p in pages:
                    title = (await p.title()).lower()
                    if low in title or low in p.url.lower():
                        self._active_page = p
                        break

        if self._active_page:
            await self._active_page.bring_to_front()
        return {
            "tab_action": action,
            "active_url": self._active_page.url if self._active_page else "",
            "tab_count": len(pages),
        }

    async def download(self, target_id_or_text: str) -> dict[str, Any]:
        page = await self.ensure_page()
        loc = await self._resolve_locator(page, target_id_or_text)
        if loc is None:
            raise ValueError(f"Could not find download element '{target_id_or_text}'.")

        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
        async with page.expect_download(timeout=15000) as dl_info:
            await loc.click(timeout=5000)
        download = await dl_info.value
        dest = DOWNLOADS_DIR / download.suggested_filename
        await download.save_as(str(dest))
        return {
            "downloaded": download.suggested_filename,
            "saved_to": str(dest),
        }

    async def close(self) -> None:
        if self._context is not None and not self.cdp_url:
            await self._context.close()
        if self._playwright is not None:
            await self._playwright.stop()
        self._context = None
        self._browser = None
        self._playwright = None
        self._active_page = None
