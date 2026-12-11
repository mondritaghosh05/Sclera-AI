"""720p JPEG screenshot capture and downscaling (used only as fallback for canvas apps)."""

from __future__ import annotations

import base64
import io
from typing import Any

from PIL import Image


async def capture_720p_jpeg(page: Any, quality: int = 72) -> dict[str, Any]:
    """Capture the current viewport and downscale to at most 1280x720 JPEG."""
    png_bytes: bytes = await page.screenshot(type="png", full_page=False)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    img.thumbnail((1280, 720), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True)
    jpeg_bytes = out.getvalue()
    return {
        "width": img.width,
        "height": img.height,
        "mime_type": "image/jpeg",
        "size_bytes": len(jpeg_bytes),
        "base64": base64.b64encode(jpeg_bytes).decode("ascii"),
    }


def capture_desktop_720p_jpeg(quality: int = 70) -> dict[str, Any]:
    """Capture the primary Windows desktop monitor via mss and downscale to <=1280x720 JPEG."""
    import mss  # type: ignore

    with mss.mss() as sct:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        img.thumbnail((1280, 720), Image.Resampling.LANCZOS)

        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality, optimize=True)
        jpeg_bytes = out.getvalue()
        return {
            "width": img.width,
            "height": img.height,
            "mime_type": "image/jpeg",
            "size_bytes": len(jpeg_bytes),
            "base64": base64.b64encode(jpeg_bytes).decode("ascii"),
        }
