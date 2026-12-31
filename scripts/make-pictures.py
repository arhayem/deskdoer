"""Draws the pictures in docs/ with made-up data, without opening a window or reading your settings.

    uv run python scripts/make-pictures.py [folder]
"""

import os
import sys
import tempfile
from pathlib import Path

os.environ["DESKDOER_CONFIG"] = str(Path(tempfile.mkdtemp()) / "config.json")

from AppKit import (  # noqa: E402
    NSAppearance,
    NSApplication,
    NSBitmapImageRep,
    NSColor,
    NSView,
)
from Foundation import NSMakeRect, NSMakeSize  # noqa: E402

from deskdoer import menubar, phrases, server  # noqa: E402
from deskdoer.services import SERVICES  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "docs")
TOOLS = {"calendar": ["list_calendar_events", "create_calendar_event"], "files": ["file_read", "move_to_trash"]}


def apps(states: dict) -> list:
    out = []
    for s in SERVICES:
        if s.beta:
            continue
        state, text, button = states.get(s.key, ("off", "Off", None))
        out.append({"key": s.key, "name": s.label, "icon": s.icon, "about": s.note, "state": state, "text": text,
                    "button": button, "tools": TOOLS.get(s.key, [])})
    return out


def call(tool: str, status: str, by: str, ago: str) -> dict:
    return {"text": phrases.activity_line(tool, status), "status": status, "by": by, "ago": ago}


IDLE = ("idle", "Ready, never used", None)
USED = {
    "calendar": ("in_use", "Used just now", None), "reminders": ("in_use", "Used 2 hr ago", None), "contacts": ("idle", "Used yesterday", None),
    "notes": ("idle", "Used 3 days ago", None), "files": ("in_use", "Used 5 min ago", None), "documents": ("idle", "Used yesterday", None),
    "mail": ("needs", "No account yet", ("Add account", "add_mail")),
    "system": ("in_use", "Used 2 hr ago", None), "weather": ("idle", "Used yesterday", None),
}
PANELS = {
    "panel": {
        "paused": False, "running": True, "problem": None, "mode": "ask", "apps": apps(USED), "today": 23, "setup": None,
        "ai": [{"key": "claude_desktop", "name": "Claude Desktop", "state": "active", "text": "In use now"},
               {"key": "claude_code", "name": "Claude Code", "state": "connected", "text": "Used 2 hr ago"},
               {"key": "cursor", "name": "Cursor", "state": "ready", "text": "Not connected"}],
        "calls": [call("list_calendar_events", "ok", "Claude Desktop", "just now"),
                  call("move_to_trash", "denied", "Claude Desktop", "5 min ago"),
                  call("create_reminder", "ok", "Claude Code", "2 hr ago")],
    },
    "first-run": {
        "paused": False, "running": True, "problem": None, "mode": "ask", "today": 0, "calls": [],
        "apps": apps({**{k: IDLE for k in ("notes", "files", "documents", "weather")}, "mail": USED["mail"],
                      **{k: ("needs", "Needs your permission", ("Allow", "ask_permission")) for k in ("calendar", "reminders", "contacts")},
                      "system": ("needs", "Needs Screen Recording", ("Allow", "open_permission"))}),
        "setup": {"connected": False, "chosen": False, "tried": False},
        "ai": [{"key": "claude_desktop", "name": "Claude Desktop", "state": "ready", "text": "Not connected"},
               {"key": "claude_code", "name": "Claude Code", "state": "ready", "text": "Not connected"}],
    },
}
PROBLEM = {**PANELS["panel"], "mode": "read_only", "calls": [], "running": False,
           "problem": {"title": "Port 3418 is taken", "text": f"Another program, perhaps a second copy of {menubar.NAME}, is using "
                       "the connection AI apps need. Quit it, then restart."}}


def appearance(dark: bool):
    return NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")


def snap(view, name: str, dark: bool) -> None:
    size = view.fittingSize()
    w, h = round(size.width), round(size.height)
    host = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
    host.setWantsLayer_(True)
    host.layer().setBackgroundColor_(NSColor.colorWithCalibratedWhite_alpha_(0.15 if dark else 0.94, 1).CGColor())
    host.layer().setCornerRadius_(14)
    host.setAppearance_(appearance(dark))
    host.addSubview_(view)
    view.setFrame_(NSMakeRect(0, 0, w, h))
    host.layoutSubtreeIfNeeded()
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, w * 2, h * 2, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
    rep.setSize_(NSMakeSize(w, h))
    host.cacheDisplayInRect_toBitmapImageRep_(host.bounds(), rep)
    path = OUT / f"{name}-{'dark' if dark else 'light'}.png"
    rep.representationUsingType_properties_(4, None).writeToFile_atomically_(str(path), True)
    print(path.name, w, h)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    NSApplication.sharedApplication()
    menubar.use_app_icon()
    shown = {**PANELS, **({"problem": PROBLEM} if "--all" in sys.argv else {})}
    for dark in (False, True):
        for name, data in shown.items():
            panel = menubar.Panel(None, None)
            panel.max_scroll = 5000
            panel.view.setAppearance_(appearance(dark))
            panel.refresh(data, force=True)
            snap(panel.view, name, dark)
        args = {"path": "~/Documents/Budget.xlsx"}
        title, text = menubar.question_text("Claude Desktop", phrases.question("move_to_trash", args), server._preview(args))
        alert = menubar.make_alert(title, text, menubar.question_buttons(None))
        alert.window().setAppearance_(appearance(dark))
        alert.window().contentView().layoutSubtreeIfNeeded()
        view = alert.window().contentView()
        size = view.frame().size
        view.widthAnchor().constraintEqualToConstant_(size.width).setActive_(True)
        view.heightAnchor().constraintEqualToConstant_(size.height).setActive_(True)
        snap(view, "question", dark)


if __name__ == "__main__":
    main()
