"""Zoom: local meeting recordings and transcripts saved by the Zoom app (~/Documents/Zoom)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .common import ToolError

ROOT = Path.home() / "Documents/Zoom"


def _meetings() -> list[Path]:
    if not ROOT.exists():
        return []
    return sorted((p for p in ROOT.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)


def _vtt_to_text(raw: str) -> str:
    lines = []
    for line in raw.splitlines():
        if not line.strip() or line.startswith("WEBVTT") or "-->" in line or re.fullmatch(r"\d+", line.strip()):
            continue
        lines.append(line.strip())
    return "\n".join(lines)


def register(mcp) -> None:
    @mcp.tool()
    def zoom_list_recordings(limit: int = 20) -> list[dict[str, Any]]:
        """List local Zoom recordings (newest first) and whether each has a transcript or chat."""
        out = []
        for m in _meetings()[:limit]:
            files = [f.name for f in m.iterdir()]
            out.append({
                "meeting": m.name,
                "modified": datetime.fromtimestamp(m.stat().st_mtime).isoformat(timespec="minutes"),
                "has_transcript": any(f.endswith(".vtt") for f in files),
                "has_chat": any("chat" in f.lower() and f.endswith(".txt") for f in files),
                "files": files[:20],
            })
        return out

    @mcp.tool()
    def zoom_read_transcript(meeting: str, max_chars: int = 60_000) -> dict[str, Any]:
        """Read a local recording's transcript (.vtt) and chat, by the folder name from zoom_list_recordings."""
        folder = (ROOT / meeting).resolve()
        if ROOT.resolve() not in folder.parents or not folder.is_dir():
            raise ToolError(f"No local recording '{meeting}'.")
        vtts = sorted(folder.glob("*.vtt"))
        chats = [p for p in folder.glob("*.txt") if "chat" in p.name.lower()]
        if not vtts and not chats:
            raise ToolError("This recording has no transcript or chat file. Zoom only saves transcripts for cloud recordings.")
        text = "\n\n".join(_vtt_to_text(p.read_text(errors="replace")) for p in vtts)
        chat = "\n".join(p.read_text(errors="replace") for p in chats)
        return {"meeting": meeting, "transcript": text[:max_chars] or None, "chat": chat[:20_000] or None}
