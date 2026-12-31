"""Activity: every tool call (tool, app, AI app, outcome) and when each AI app was last seen.

Only names, outcomes and a short kind of error are stored: never arguments, results, file paths or error messages.
"""

from __future__ import annotations

import contextvars
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

DB = Path.home() / "Library/Application Support/deskdoer/activity.db"
current_client: contextvars.ContextVar[str] = contextvars.ContextVar("deskdoer_client", default="unknown")
_lock = threading.Lock()

CLIENT_NAMES = {  # clientInfo.name -> display name
    "claude-code": "Claude Code",
    "claude-ai": "Claude Desktop",
    "claude desktop": "Claude Desktop",
    "cursor": "Cursor",
    "cursor-vscode": "Cursor",
    "visual studio code": "VS Code",
    "vscode": "VS Code",
}


def display_client(raw: str | None) -> str:
    if not raw:
        return "Unknown AI app"
    low = raw.lower()
    for key, name in CLIENT_NAMES.items():
        if low == key or low.startswith(key):
            return name
    if "mcp-remote" in low:
        return "Claude Desktop"
    # The AI app chooses this name, and it is shown when asking permission
    return "".join(ch for ch in raw if ch.isalnum() or ch in " ._-").strip()[:40] or "Unknown AI app"


_KIND = re.compile(r"[A-Za-z]{1,40}")  # an exception's class name, or one of our own words


def kind(note: str) -> str:
    """The note as it may be stored: one plain word. Anything longer could be an error message, so it is dropped."""
    return note if not note or _KIND.fullmatch(note) else "Error"


def scrub() -> None:
    """Older versions stored error messages. Reduce them, and overwrite the space they took up."""
    with _lock:
        c = _conn()
        old = [(kind(n), rowid) for rowid, n in c.execute("select rowid, note from calls where note <> ''") if kind(n) != n]
        if old:
            c.execute("pragma secure_delete = on")
            c.executemany("update calls set note = ? where rowid = ?", old)
            c.commit()
            c.execute("vacuum")
        c.close()


def _conn() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=5)
    c.execute("create table if not exists calls (ts real, tool text, service text, client text, status text, ms integer, note text)")
    c.execute("create table if not exists clients (name text primary key, last_seen real)")
    c.execute("create index if not exists calls_ts on calls(ts)")
    return c


def record_call(tool: str, service: str, client: str, status: str, ms: int, note: str = "") -> None:
    with _lock:
        c = _conn()
        c.execute("insert into calls values (?,?,?,?,?,?,?)", (time.time(), tool, service, client, status, ms, kind(note)))
        c.commit()
        c.close()


def seen_client(client: str) -> None:
    with _lock:
        c = _conn()
        c.execute("insert into clients values (?, ?) on conflict(name) do update set last_seen = excluded.last_seen",
                  (client, time.time()))
        c.commit()
        c.close()


def recent_calls(limit: int = 8) -> list[dict[str, Any]]:
    c = _conn()
    rows = c.execute("select ts, tool, service, client, status, note from calls order by ts desc limit ?", (limit,)).fetchall()
    c.close()
    return [dict(zip(("ts", "tool", "service", "client", "status", "note"), r)) for r in rows]


def today_summary() -> dict[str, Any]:
    start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    c = _conn()
    calls, tools, clients = c.execute(
        "select count(*), count(distinct tool), count(distinct client) from calls where ts >= ?", (start,)).fetchone()
    per_client = c.execute(
        "select client, count(*) from calls where ts >= ? group by client order by 2 desc", (start,)).fetchall()
    c.close()
    return {"calls": calls, "tools": tools, "clients": clients, "per_client": per_client}


def service_last_used() -> dict[str, float]:
    c = _conn()
    rows = c.execute("select service, max(ts) from calls where status = 'ok' group by service").fetchall()
    c.close()
    return dict(rows)


def clients_last_seen() -> dict[str, float]:
    c = _conn()
    rows = c.execute("select name, last_seen from clients").fetchall()
    c.close()
    return dict(rows)


def ago(ts: float) -> str:
    d = time.time() - ts
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} hr ago"
    n = int(d // 86400)
    return "yesterday" if n == 1 else f"{n} days ago"
