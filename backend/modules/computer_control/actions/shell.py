"""Safe local file and folder operations for Windows user directories."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

_NAMED_USER_DIRS = {
    "documents": "Documents",
    "downloads": "Downloads",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
}


def resolve_user_path(raw_path: str) -> Path:
    """Resolve a path, defaulting relative/named folders to the user's home directory."""
    cleaned = raw_path.strip().strip('"').strip("'")
    if not cleaned:
        return Path.home() / "Documents"

    parts = Path(cleaned).parts
    if parts:
        first_low = parts[0].lower()
        if first_low in _NAMED_USER_DIRS:
            base = Path.home() / _NAMED_USER_DIRS[first_low]
            return (base.joinpath(*parts[1:])).resolve()

    p = Path(cleaned).expanduser()
    if not p.is_absolute():
        p = Path.home() / "Documents" / p
    return p.resolve()


def validate_safe_path(path: Path, *, allow_read_only: bool = False) -> None:
    """Block system directories and sensitive .env files from modification."""
    name_low = path.name.lower()
    if name_low == ".env" or name_low.startswith(".env."):
        raise PermissionError(f"Access to sensitive file '{path.name}' is blocked.")

    if allow_read_only:
        return

    norm = str(path).lower().replace("/", "\\")
    blocked_prefixes = (
        "c:\\windows",
        "c:\\program files",
        "c:\\program files (x86)",
        "c:\\programdata",
        "c:\\$recycle.bin",
    )
    for prefix in blocked_prefixes:
        if norm == prefix or norm.startswith(prefix + "\\"):
            raise PermissionError(f"Modification inside system directory '{path}' is blocked.")


class LocalFileManager:
    """Provides safe local file/folder listing, creation, copying, and moving."""

    async def list_dir(
        self,
        path: str = "Documents",
        *,
        open_in_explorer: bool = False,
    ) -> dict[str, Any]:
        target = resolve_user_path(path)
        validate_safe_path(target, allow_read_only=True)
        if not target.exists():
            raise FileNotFoundError(f"Directory does not exist: {target}")
        if not target.is_dir():
            raise NotADirectoryError(f"Not a directory: {target}")

        def _scan() -> list[dict[str, Any]]:
            entries: list[dict[str, Any]] = []
            for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:100]:
                if item.name.lower().startswith(".env"):
                    continue
                entries.append(
                    {
                        "name": item.name,
                        "type": "folder" if item.is_dir() else "file",
                        "size_bytes": item.stat().st_size if item.is_file() else None,
                    }
                )
            return entries

        entries = await asyncio.to_thread(_scan)
        if open_in_explorer and os.name == "nt":
            subprocess.Popen(["explorer", str(target)])
        return {"path": str(target), "count": len(entries), "entries": entries}

    async def create_folder(
        self,
        path: str,
        *,
        open_in_explorer: bool = False,
    ) -> dict[str, Any]:
        target = resolve_user_path(path)
        validate_safe_path(target)
        await asyncio.to_thread(target.mkdir, parents=True, exist_ok=True)
        if open_in_explorer and os.name == "nt":
            subprocess.Popen(["explorer", str(target)])
        return {"created": str(target)}

    async def copy_file(self, source: str, destination: str) -> dict[str, Any]:
        src = resolve_user_path(source)
        dst = resolve_user_path(destination)
        validate_safe_path(src, allow_read_only=True)
        validate_safe_path(dst)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {src}")
        if dst.exists() and dst.is_dir():
            dst = dst / src.name
            validate_safe_path(dst)

        await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
        if src.is_dir():
            await asyncio.to_thread(shutil.copytree, src, dst, dirs_exist_ok=True)
        else:
            await asyncio.to_thread(shutil.copy2, src, dst)
        return {"copied_from": str(src), "copied_to": str(dst)}

    async def move_or_rename(self, source: str, destination: str) -> dict[str, Any]:
        src = resolve_user_path(source)
        dst = resolve_user_path(destination)
        validate_safe_path(src)
        validate_safe_path(dst)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {src}")
        if dst.exists() and dst.is_dir():
            dst = dst / src.name
            validate_safe_path(dst)

        await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.move, str(src), str(dst))
        return {"moved_from": str(src), "moved_to": str(dst)}

    async def read_document(
        self,
        file_path: str,
        *,
        search_query: str | None = None,
        start_page: int = 1,
        end_page: int = 10,
    ) -> dict[str, Any]:
        """Extract real text from local .pdf, .txt, .md, or .docx files."""
        target = resolve_user_path(file_path)
        validate_safe_path(target, allow_read_only=True)
        if not target.exists():
            raise FileNotFoundError(f"Document not found: {target}")
        if not target.is_file():
            raise IsADirectoryError(f"Path is a directory, not a file: {target}")

        ext = target.suffix.lower()

        def _extract() -> dict[str, Any]:
            if ext == ".pdf":
                from pypdf import PdfReader  # type: ignore

                reader = PdfReader(str(target))
                total_pages = len(reader.pages)
                s_idx = max(0, start_page - 1)
                e_idx = min(total_pages, max(start_page, end_page))
                pages_text: list[str] = []
                matches: list[dict[str, Any]] = []
                q_low = search_query.strip().lower() if search_query else None

                for idx in range(s_idx, e_idx):
                    txt = (reader.pages[idx].extract_text() or "").strip()
                    pages_text.append(f"--- Page {idx + 1} ---\n{txt}")
                    if q_low and q_low in txt.lower():
                        pos = txt.lower().find(q_low)
                        snippet = txt[max(0, pos - 120) : pos + 280].replace("\n", " ")
                        matches.append({"page": idx + 1, "snippet": snippet})

                combined = "\n\n".join(pages_text)
                return {
                    "file_path": str(target),
                    "format": "pdf",
                    "total_pages": total_pages,
                    "pages_read": f"{s_idx + 1}-{e_idx}",
                    "search_matches": matches,
                    "text": combined[:12000],
                    "truncated": len(combined) > 12000,
                }

            if ext == ".docx":
                with zipfile.ZipFile(str(target), "r") as zf:
                    xml_bytes = zf.read("word/document.xml")
                root = ET.fromstring(xml_bytes)
                paragraphs: list[str] = []
                for p in root.iter():
                    if p.tag.endswith("}p"):
                        texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                        if texts:
                            paragraphs.append("".join(texts))
                full_text = "\n".join(paragraphs)
            else:
                full_text = target.read_text(encoding="utf-8", errors="replace")

            matches: list[dict[str, Any]] = []
            if search_query and search_query.strip():
                q_low = search_query.strip().lower()
                for line_no, line in enumerate(full_text.splitlines(), 1):
                    if q_low in line.lower():
                        matches.append({"line": line_no, "snippet": line[:280]})
                        if len(matches) >= 20:
                            break

            return {
                "file_path": str(target),
                "format": ext.lstrip(".") or "text",
                "search_matches": matches,
                "text": full_text[:12000],
                "truncated": len(full_text) > 12000,
            }

        result = await asyncio.to_thread(_extract)
        return {
            "verified": True,
            "actual_state": f"Read {result['file_path']}",
            "error": None,
            **result,
        }
