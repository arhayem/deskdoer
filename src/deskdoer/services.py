"""Services, modes and the settings file shared by the server and the menu bar app.

Kept free of heavy imports so the menu bar app can load it quickly.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .common import CONFIG_PATH, has_password, load_config


@dataclass(frozen=True)
class Service:
    key: str
    label: str
    register: str  # "module:function"
    default: bool
    permission: str | None = None  # System Settings privacy pane anchor
    note: str = ""  # short description under the name
    icon: str = "circle"
    requires_app: tuple[str, ...] = ()  # any of these paths must exist
    install_url: str | None = None
    credential: str | None = None  # keychain service holding a token ("Connect")
    beta: bool = False


SERVICES: list[Service] = [
    Service("mail", "Mail", "deskdoer.mail:register", True, None, "Writes drafts, never sends", "envelope"),
    Service("calendar", "Calendar", "deskdoer.eventkit:register_calendar", True, "Privacy_Calendars", icon="calendar"),
    Service("contacts", "Contacts", "deskdoer.contacts:register", True, "Privacy_Contacts", icon="person.crop.circle"),
    Service("reminders", "Reminders", "deskdoer.eventkit:register_reminders", True, "Privacy_Reminders", icon="checklist"),
    Service("notes", "Notes", "deskdoer.notes:register", True, "Privacy_Automation", icon="note.text"),
    Service("messages", "Messages", "deskdoer.messages:register", False, "Privacy_AllFiles", "Reads your texts. Sending is a separate choice", "message"),
    Service("files", "Files", "deskdoer.files:register", True, None, "Your folders and drives, never hidden or system files", "folder"),
    Service("documents", "Documents", "deskdoer.documents:register", True, None, "PDF, Word, Excel and PowerPoint", "doc.text"),
    Service("web", "Web browser", "deskdoer.webauto:register", False, None, "Its own browser, separate from yours", "globe"),
    Service("shortcuts", "Shortcuts", "deskdoer.system:register_shortcuts", False, icon="square.2.layers.3d"),
    Service("music", "Music", "deskdoer.system:register_music", False, "Privacy_Automation", icon="music.note"),
    Service("system", "Screenshots and time", "deskdoer.system:register_system", True, "Privacy_ScreenCapture", icon="clock"),
    Service("weather", "Weather", "deskdoer.weather:register", True, None, "From Open-Meteo", "cloud.sun"),
    Service("stocks", "Stocks", "deskdoer.stocks:register", True, None, "Delayed prices from Yahoo, an unofficial source", "chart.line.uptrend.xyaxis", beta=True),
    Service("obsidian", "Obsidian", "deskdoer.obsidian:register", True, None, "Notes in your vaults", "diamond",
            requires_app=("/Applications/Obsidian.app",), install_url="https://obsidian.md/download"),
    Service("zoom", "Zoom", "deskdoer.zoom:register", True, None, "Recordings saved on this Mac", "video",
            requires_app=("/Applications/zoom.us.app",), install_url="https://zoom.us/download"),
    Service("todoist", "Todoist", "deskdoer.todoist:register", True, None, "Tasks and projects", "checkmark.circle",
            credential="deskdoer-todoist", beta=True),
    Service("omnifocus", "OmniFocus", "deskdoer.omnifocus:register", True, "Privacy_Automation", icon="checkmark.seal",
            requires_app=("/Applications/OmniFocus 4.app", "/Applications/OmniFocus.app"),
            install_url="https://www.omnigroup.com/omnifocus", beta=True),
]

BY_KEY = {s.key: s for s in SERVICES}

# Tools that only look. Everything else counts as a change: read-only mode blocks it and strict mode asks first.
# A new tool is therefore treated as a change until it is added here.
READ_TOOLS = {
    "list_email_accounts", "list_email_folders", "list_emails", "search_emails", "read_email",
    "list_calendar_names", "list_calendar_events", "search_contacts", "list_contacts", "get_contact",
    "get_reminder_lists", "list_reminders", "list_note_folders", "list_notes", "search_notes", "read_note",
    "list_message_chats", "read_messages", "search_messages",
    "file_list", "file_read", "file_search", "finder_reveal", "pdf_read", "word_read", "excel_read", "ppt_read",
    "web_navigate", "web_read", "web_find", "web_wait_for", "web_extract", "web_screenshot", "web_show",
    "web_session_list", "web_session_close",
    "shortcuts_list", "music_now_playing", "get_datetime", "get_weather", "stocks_search_symbol", "stocks_get_quote",
    "obsidian_list_vaults", "obsidian_search_notes", "obsidian_read_note", "zoom_list_recordings", "zoom_read_transcript",
    "todoist_list_projects", "todoist_list_tasks", "omnifocus_list_tasks",
}

# Ask first (strict) asks about these every time; the others can be allowed for a while.
ALWAYS_ASK = {
    "delete_contact", "delete_calendar_event", "delete_reminder", "move_to_trash", "web_session_delete",
    "send_message", "shortcuts_run",
}

# Tools that only look, but send an address or text to a website you may not know. Asked about like a change.
OUTGOING = {"web_navigate"}

OPTION_DEFAULTS = {"strict": True}

# The one safety setting, from safest to loosest. Stored as two options so older settings keep their meaning.
MODES = ("read_only", "ask", "allow")


def mode(cfg: dict | None = None) -> str:
    cfg = load_config() if cfg is None else cfg
    return "read_only" if option("read_only", cfg=cfg) else "ask" if option("strict", cfg=cfg) else "allow"


def set_mode(m: str) -> None:
    assert m in MODES
    cfg = load_config()
    cfg.setdefault("options", {}).update(read_only=m == "read_only", strict=m != "allow")
    save_config(cfg)


def changes(tool: str, args: dict | None = None) -> bool:
    """Whether this call changes something (or saves a file)."""
    return tool not in READ_TOOLS or (tool == "web_screenshot" and bool((args or {}).get("save_to")))


# ------------------------------------------------------------------ settings

def enabled(key: str, cfg: dict | None = None) -> bool:
    cfg = load_config() if cfg is None else cfg
    return bool(cfg.get("services", {}).get(key, BY_KEY[key].default))


def option(name: str, cfg: dict | None = None) -> bool:
    cfg = load_config() if cfg is None else cfg
    return bool(cfg.get("options", {}).get(name, OPTION_DEFAULTS.get(name, False)))


def save_config(cfg: dict) -> None:
    """Write the settings file atomically (private to the user)."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CONFIG_PATH.parent, prefix=".config-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)


def set_enabled(key: str, on: bool) -> None:
    cfg = load_config()
    cfg.setdefault("services", {})[key] = on
    save_config(cfg)


def set_option(name: str, on: bool) -> None:
    cfg = load_config()
    cfg.setdefault("options", {})[name] = on
    save_config(cfg)


# ------------------------------------------------------------------ status

def has_credential(s: Service) -> bool:
    return not s.credential or has_password(s.credential)


def installed(s: Service) -> bool:
    return not s.requires_app or any(Path(p).exists() for p in s.requires_app)


def visible(s: Service, cfg: dict) -> bool:
    return not s.beta or option("beta_tools", cfg=cfg)


def usable(key: str, cfg: dict | None = None) -> bool:
    """Whether a service's tools should be offered to AI apps right now."""
    cfg = load_config() if cfg is None else cfg
    s = BY_KEY[key]
    return enabled(key, cfg) and visible(s, cfg) and installed(s)


def status(s: Service, cfg: dict, last_used: dict[str, float]) -> tuple[str, str, tuple[str, str] | None]:
    """(state, text, button). state: not_installed, off, needs, in_use, idle. button: (title, action) or None."""
    from .activity import ago
    from .readiness import need

    if not installed(s):
        return "not_installed", "Not installed", ("Get it", "install") if s.install_url else None
    if not enabled(s.key, cfg):
        return "off", "Off", None
    missing = need(s, cfg)
    if missing:
        return "needs", missing.text, (missing.button, missing.action)
    ts = last_used.get(s.key)
    if ts and time.time() - ts < 86400:
        return "in_use", f"Used {ago(ts)}", None
    return "idle", f"Used {ago(ts)}" if ts else "Ready, never used", None
