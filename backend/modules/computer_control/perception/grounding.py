"""Canvas detection and coordinate-based grounding fallback."""

from __future__ import annotations

from typing import Any, Literal

ClickType = Literal["single", "double", "right"]

_CANVAS_CHECK_JS = """
() => {
  const canvases = Array.from(document.querySelectorAll('canvas'));
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 720;
  const viewportArea = vw * vh;
  let maxCanvasArea = 0;
  for (const c of canvases) {
    const r = c.getBoundingClientRect();
    maxCanvasArea = Math.max(maxCanvasArea, r.width * r.height);
  }
  return viewportArea > 0 && (maxCanvasArea / viewportArea) >= 0.25;
}
"""


async def detect_canvas_heavy_page(page: Any) -> bool:
    """Return True when a large <canvas> dominates the viewport (e.g. Google Sheets)."""
    try:
        return bool(await page.evaluate(_CANVAS_CHECK_JS))
    except Exception:
        return False


async def click_at_coordinates(
    page: Any,
    x: int,
    y: int,
    click_type: ClickType = "single",
) -> None:
    """Perform a human-like mouse click at viewport coordinates (x, y)."""
    if click_type == "double":
        await page.mouse.dblclick(x, y)
    elif click_type == "right":
        await page.mouse.click(x, y, button="right")
    else:
        await page.mouse.click(x, y, button="left")
