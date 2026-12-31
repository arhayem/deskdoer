"""Obsidian: read, search and write notes in your vaults (plain Markdown files)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .common import ToolError

REGISTRY = Path.home() / "Library/Application Support/obsidian/obsidian.json"


def _vaults() -> dict[str, Path]:
    if not REGISTRY.exists():
        raise ToolError("No Obsidian vaults found (open Obsidian once to create one).")
    data = json.loads(REGISTRY.read_text())
    out = {}
    for v in data.get("vaults", {}).values():
        p = Path(v["path"])
        if p.exists():
            out[p.name] = p
    return out


def _vault(name: str | None) -> Path:
    vs = _vaults()
    if not vs:
        raise ToolError("No Obsidian vaults found.")
    if not name:
        return next(iter(vs.values()))
    for k, p in vs.items():
        if k.lower() == name.lower():
            return p
    raise ToolError(f"No vault '{name}'. Vaults: {', '.join(vs)}")


def _note_path(vault: Path, note: str) -> Path:
    p = (vault / (note if note.endswith(".md") else note + ".md")).resolve()
    if vault.resolve() not in p.parents:
        raise ToolError("That path is outside the vault.")
    return p


def register(mcp) -> None:
    @mcp.tool()
    def obsidian_list_vaults() -> list[dict[str, Any]]:
        """List Obsidian vaults with their note counts."""
        return [{"vault": k, "path": str(p), "notes": sum(1 for _ in p.rglob("*.md"))} for k, p in _vaults().items()]

    @mcp.tool()
    def obsidian_search_notes(query: str, vault: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
        """Search note titles and text in a vault (all words must match), most recently changed first."""
        root = _vault(vault)
        terms = query.lower().split()
        hits = []
        for p in root.rglob("*.md"):
            if any(part.startswith(".") for part in p.relative_to(root).parts):
                continue
            try:
                text = p.read_text(errors="replace")
            except OSError:
                continue
            hay = (p.stem + " " + text).lower()
            if all(t in hay for t in terms):
                i = text.lower().find(terms[0]) if terms else 0
                hits.append({"note": str(p.relative_to(root))[:-3], "modified": p.stat().st_mtime,
                             "snippet": text[max(0, i - 80): i + 160].replace("\n", " ")})
        hits.sort(key=lambda h: h["modified"], reverse=True)
        for h in hits:
            h["modified"] = datetime.fromtimestamp(h["modified"]).isoformat(timespec="minutes")
        return hits[:limit]

    @mcp.tool()
    def obsidian_read_note(note: str, vault: str | None = None) -> dict[str, Any]:
        """Read a note by its path inside the vault (without .md)."""
        root = _vault(vault)
        p = _note_path(root, note)
        if not p.exists():
            raise ToolError(f"No note '{note}'.")
        return {"note": note, "vault": root.name, "text": p.read_text(errors="replace")}

    @mcp.tool()
    def obsidian_write_note(note: str, text: str, vault: str | None = None, append: bool = True) -> dict[str, Any]:
        """Append to a note (default) or create it; append=false replaces an existing note's text."""
        root = _vault(vault)
        p = _note_path(root, note)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and append:
            existing = p.read_text(errors="replace")
            p.write_text(existing.rstrip("\n") + "\n\n" + text + "\n")
        else:
            p.write_text(text + "\n")
        return {"note": note, "vault": root.name, "saved": True}
