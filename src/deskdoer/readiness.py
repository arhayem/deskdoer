"""What an app still needs before AI apps can use it: an account, a browser or a macOS permission.

Every check here only looks. None of them makes macOS ask for a permission.
"""

from __future__ import annotations

import ctypes
import json
import os
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .common import HOME


@dataclass(frozen=True)
class Need:
    text: str
    button: str
    action: str  # what the panel does: add_mail, install_browser, ask_permission, open_permission, connect


ALLOWED, NOT_ASKED, DENIED, UNKNOWN = "allowed", "not asked", "denied", "unknown"


def _from_status(n: int, ok: tuple[int, ...]) -> str:
    return ALLOWED if n in ok else NOT_ASKED if n == 0 else DENIED


def _event_kit(kind: int) -> str:
    from EventKit import EKEventStore

    return _from_status(EKEventStore.authorizationStatusForEntityType_(kind), (3,))


def _contacts() -> str:
    from Contacts import CNContactStore

    return _from_status(CNContactStore.authorizationStatusForEntityType_(0), (3, 4))


def _full_disk() -> str:
    try:
        with open(HOME / "Library/Messages/chat.db", "rb"):
            return ALLOWED
    except PermissionError:
        return DENIED
    except OSError:
        return UNKNOWN


def _screen() -> str:
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
    return ALLOWED if cg.CGPreflightScreenCaptureAccess() else DENIED


class _AEDesc(ctypes.Structure):
    _pack_ = 2
    _fields_ = [("type", ctypes.c_uint32), ("handle", ctypes.c_void_p)]


def _automation(bundle_id: str) -> str:
    """Whether another app may be controlled. macOS only knows while that app is open."""
    cs = ctypes.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
    code = lambda s: int.from_bytes(s.encode(), "big")
    desc, raw = _AEDesc(), bundle_id.encode()
    if cs.AECreateDesc(ctypes.c_uint32(code("bund")), raw, ctypes.c_long(len(raw)), ctypes.byref(desc)) != 0:
        return UNKNOWN
    try:
        cs.AEDeterminePermissionToAutomateTarget.restype = ctypes.c_int32
        r = cs.AEDeterminePermissionToAutomateTarget(ctypes.byref(desc), ctypes.c_uint32(code("****")),
                                                     ctypes.c_uint32(code("****")), ctypes.c_bool(False))
    finally:
        cs.AEDisposeDesc(ctypes.byref(desc))
    return {0: ALLOWED, -1743: DENIED, -1744: NOT_ASKED}.get(r, UNKNOWN)


CHECKS = {
    "calendar": lambda: _event_kit(0),
    "reminders": lambda: _event_kit(1),
    "contacts": _contacts,
    "messages": _full_disk,
    "system": _screen,
    "notes": lambda: _automation("com.apple.Notes"),
    "music": lambda: _automation("com.apple.Music"),
    "omnifocus": lambda: _automation("com.omnigroup.OmniFocus4"),
}
CAN_ASK = {"calendar", "reminders", "contacts"}  # macOS shows its question when asked; the others are set by hand
PERMISSION_NAMES = {"calendar": "Calendars", "reminders": "Reminders", "contacts": "Contacts", "messages": "Full Disk Access",
                    "system": "Screen Recording", "notes": "Automation", "music": "Automation", "omnifocus": "Automation"}
_seen: dict[str, tuple[float, str]] = {}


def permission(key: str) -> str:
    """allowed, not asked, denied or unknown (looked up again every few seconds)."""
    if key not in CHECKS:
        return ALLOWED
    t, state = _seen.get(key, (0.0, ""))
    if time.monotonic() - t > 3 or not state:
        try:
            state = CHECKS[key]()
        except Exception:
            state = UNKNOWN
        _seen[key] = (time.monotonic(), state)
    return state


@cache
def _browser_folders() -> list[str]:
    import playwright

    d = json.loads((Path(playwright.__file__).parent / "driver/package/browsers.json").read_text())
    rev = {b["name"]: b["revision"] for b in d["browsers"]}
    return [f"chromium-{rev['chromium']}", f"chromium_headless_shell-{rev['chromium-headless-shell']}"]


def browser_installed() -> bool:
    """Whether the browser this version of Playwright needs has been downloaded completely."""
    root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or HOME / "Library/Caches/ms-playwright")
    try:
        return all((root / f / "INSTALLATION_COMPLETE").exists() for f in _browser_folders())
    except Exception:
        return False


def need(s, cfg: dict) -> Need | None:
    from .services import has_credential

    if s.key == "mail" and not cfg.get("mail_accounts"):
        return Need("No account yet", "Add account", "add_mail")
    if s.key == "web" and not browser_installed():
        return Need("Needs its browser", "Download", "install_browser")
    if not has_credential(s):
        return Need("Not signed in", "Sign in", "connect")
    state = permission(s.key)
    if s.key in CAN_ASK and state == NOT_ASKED:
        return Need("Needs your permission", "Allow", "ask_permission")
    if state == DENIED:
        what = PERMISSION_NAMES[s.key]
        return Need(f"Needs {what}", "Allow", "open_permission")
    return None
