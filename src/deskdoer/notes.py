"""Apple Notes through JavaScript for Automation (Notes has no other API)."""

from __future__ import annotations

import html
from typing import Any

from .common import run_jxa

_LIST = r"""
function main(a) {
  const Notes = Application('Notes');
  let notes = a.folder ? Notes.folders.byName(a.folder).notes : Notes.notes;
  const n = Math.min(notes.length, a.scan);
  const names = notes.name(), ids = notes.id(), mods = notes.modificationDate();
  const folders = a.withFolder ? notes.container.name() : null;
  const out = [];
  for (let i = 0; i < names.length; i++) {
    out.push({id: ids[i], title: names[i], modified: mods[i].toISOString(), folder: folders ? folders[i] : (a.folder || null)});
  }
  out.sort((x, y) => y.modified.localeCompare(x.modified));
  return out.slice(0, a.limit);
}
"""

_SEARCH = r"""
function main(a) {
  const Notes = Application('Notes');
  const q = a.query.toLowerCase();
  const notes = Notes.notes;
  const names = notes.name(), ids = notes.id(), mods = notes.modificationDate();
  const texts = a.body ? notes.plaintext() : null;
  const out = [];
  for (let i = 0; i < names.length; i++) {
    const hay = (names[i] + ' ' + (texts ? texts[i] : '')).toLowerCase();
    if (q.split(/\s+/).every(t => hay.includes(t))) {
      const o = {id: ids[i], title: names[i], modified: mods[i].toISOString()};
      if (texts) { const p = texts[i].toLowerCase().indexOf(q.split(/\s+/)[0]); o.snippet = texts[i].substring(Math.max(0, p - 80), p + 160); }
      out.push(o);
    }
  }
  out.sort((x, y) => y.modified.localeCompare(x.modified));
  return out.slice(0, a.limit);
}
"""

_READ = r"""
function main(a) {
  const n = Application('Notes').notes.byId(a.id);
  return {id: n.id(), title: n.name(), folder: n.container().name(), modified: n.modificationDate().toISOString(),
          created: n.creationDate().toISOString(), text: n.plaintext()};
}
"""

_CREATE = r"""
function main(a) {
  const Notes = Application('Notes');
  const folder = a.folder ? Notes.folders.byName(a.folder) : Notes.defaultAccount().defaultFolder();
  const note = Notes.Note({body: a.html});
  folder.notes.push(note);
  return {id: note.id(), title: note.name(), folder: folder.name()};
}
"""

_UPDATE = r"""
function main(a) {
  const n = Application('Notes').notes.byId(a.id);
  if (a.append) { n.body = n.body() + a.html; } else { n.body = a.html; }
  return {id: n.id(), title: n.name()};
}
"""

_FOLDERS = r"""
function main(a) {
  const Notes = Application('Notes');
  const out = [];
  Notes.accounts().forEach(acc => acc.folders().forEach(f => out.push({account: acc.name(), folder: f.name(), notes: f.notes.length})));
  return out;
}
"""


def _to_html(title: str | None, body: str) -> str:
    parts = []
    if title:
        parts.append(f"<div><h1>{html.escape(title)}</h1></div>")
    for line in body.splitlines() or [""]:
        parts.append(f"<div>{html.escape(line) or '<br>'}</div>")
    return "".join(parts)


def register(mcp) -> None:
    @mcp.tool()
    def list_note_folders() -> list[dict[str, Any]]:
        """List Notes accounts and folders with note counts."""
        return run_jxa(_FOLDERS)

    @mcp.tool()
    def list_notes(folder: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """List notes, most recently modified first (optionally in one folder)."""
        return run_jxa(_LIST, {"folder": folder, "limit": limit, "scan": 100000, "withFolder": folder is None})

    @mcp.tool()
    def search_notes(query: str, search_body: bool = True, limit: int = 25) -> list[dict[str, Any]]:
        """Search notes by title and (by default) body text; all words must match."""
        return run_jxa(_SEARCH, {"query": query, "body": search_body, "limit": limit}, timeout=180)

    @mcp.tool()
    def read_note(note_id: str) -> dict[str, Any]:
        """Read a note's full text."""
        return run_jxa(_READ, {"id": note_id})

    @mcp.tool()
    def create_note(title: str, body: str, folder: str | None = None) -> dict[str, Any]:
        """Create a note (plain text body; the title becomes the first line)."""
        return run_jxa(_CREATE, {"html": _to_html(title, body), "folder": folder})

    @mcp.tool()
    def update_note(note_id: str, body: str, append: bool = True) -> dict[str, Any]:
        """Append text to a note (default), or replace its whole body when append is false."""
        return run_jxa(_UPDATE, {"id": note_id, "html": _to_html(None, body), "append": append})
