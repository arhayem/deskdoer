"""Files and Finder: list, read, search (Spotlight), write, reveal. common.safe_path decides what is allowed."""

from __future__ import annotations

import subprocess
from datetime import datetime
from typing import Any

from .common import ToolError, move_to_bin, safe_path

TEXT_LIMIT = 200_000


def _info(p) -> dict[str, Any]:
    st = p.stat()
    return {
        "path": str(p),
        "name": p.name,
        "kind": "folder" if p.is_dir() else "file",
        "size": st.st_size if p.is_file() else None,
        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes"),
    }


def register(mcp) -> None:
    @mcp.tool()
    def file_list(path: str = "~", show_hidden: bool = False, limit: int = 500) -> list[dict[str, Any]]:
        """List a folder's contents (folders first, then files by name)."""
        p = safe_path(path, must_exist=True)
        if not p.is_dir():
            raise ToolError(f"{p} is not a folder.")
        items = [c for c in p.iterdir() if show_hidden or not c.name.startswith(".")]
        items.sort(key=lambda c: (not c.is_dir(), c.name.lower()))
        return [_info(c) for c in items[:limit]]

    @mcp.tool()
    def file_read(path: str, max_chars: int = 50_000) -> dict[str, Any]:
        """Read a text file. For PDF/Word/Excel/PowerPoint use the document tools."""
        p = safe_path(path, must_exist=True)
        if p.is_dir():
            raise ToolError(f"{p} is a folder.")
        data = p.read_bytes()[:TEXT_LIMIT * 4]
        if b"\x00" in data[:4096]:
            raise ToolError(f"{p.name} looks like a binary file.")
        text = data.decode("utf-8", errors="replace")
        return {"path": str(p), "text": text[:max_chars], "truncated": len(text) > max_chars}

    @mcp.tool()
    def file_search(query: str, folder: str = "~", name_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
        """Search files with Spotlight: by file name, or (default) by name and content."""
        root = safe_path(folder, must_exist=True)
        cmd = ["mdfind", "-onlyin", str(root)]
        cmd += ["-name", query] if name_only else [query]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out = []
        for line in r.stdout.splitlines():
            try:
                p = safe_path(line, must_exist=True)
            except ToolError:
                continue
            out.append(_info(p))
            if len(out) >= limit:
                break
        return out

    @mcp.tool()
    def file_write(path: str, text: str, overwrite: bool = False) -> dict[str, Any]:
        """Write a text file. Refuses to replace an existing file unless overwrite is true."""
        p = safe_path(path, write=True)
        if p.exists() and not overwrite:
            raise ToolError(f"{p} already exists. Pass overwrite=true to replace it.")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return _info(p)

    @mcp.tool()
    def finder_reveal(path: str) -> dict[str, Any]:
        """Show a file or folder in a Finder window."""
        p = safe_path(path, must_exist=True)
        subprocess.run(["open", "-R", str(p)], check=False)
        return {"revealed": str(p)}

    @mcp.tool()
    def move_to_trash(path: str) -> dict[str, Any]:
        """Move a file or folder to the Bin (recoverable). Nothing is ever deleted permanently."""
        p = safe_path(path, must_exist=True, write=True)
        return {"moved_to_bin": str(p), "now_at": move_to_bin(p)}
