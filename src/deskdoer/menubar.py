"""Deskdoer's menu bar app and its panel.

The panel, top to bottom: anything that needs you, first-run steps, AI apps (first until one is connected), the safety
setting, what AI apps can use, and what they did last. Panel draws plain data from collect(), so it can be drawn
without the server or this Mac's settings (scripts/make-pictures.py).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import objc
from AppKit import (
    NSAlert,
    NSApplication,
    NSAttributedString,
    NSButton,
    NSColor,
    NSFont,
    NSGridView,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSModalPanelRunLoopMode,
    NSPopover,
    NSScrollView,
    NSSecureTextField,
    NSSegmentedControl,
    NSStatusBar,
    NSTextField,
    NSTextView,
    NSView,
    NSViewController,
    NSWorkspace,
)
from Foundation import NSURL, NSMakePoint, NSMakeRect, NSObject, NSProcessInfo, NSRunLoop, NSTimer
from PyObjCTools import AppHelper

from . import activity, clients, phrases, readiness, safelog, server, uninstall
from .clients import TOOL_PATH
from .common import CONFIG_PATH, NAME, ToolError, delete_password, load_config, move_to_bin, save_password
from .safelog import LOG, log
from .services import (
    BY_KEY,
    MODES,
    SERVICES,
    changes,
    has_credential,
    mode,
    option,
    save_config,
    set_enabled,
    set_mode,
    set_option,
    status,
    visible,
)
from .ui import (
    ACCENT,
    CARD_W,
    CENTER_X,
    CENTER_Y,
    FILL,
    GREY,
    LEADING,
    PAD,
    ROW_PAD,
    STATUS_SYMBOL,
    WARN,
    WIDTH,
    Controls,
    Flipped,
    H,
    V,
    card,
    fixed,
    label,
    line,
    logo,
    picture,
    pin,
    roomy,
    spacer,
    stack,
    symbol,
)

REPO = Path(__file__).resolve().parents[2]  # only a real source folder when it holds .git
GITHUB = "https://github.com/arhayem/deskdoer"
RELEASES = "https://api.github.com/repos/arhayem/deskdoer/releases/latest"
AGENT = uninstall.AGENT
MAX_SCROLL = 600
APPROVAL_TIMEOUT = 120.0
FIRST_BUTTON = 1000
TRY_THIS = "What's on my calendar today?"

MODE_TITLES = {"read_only": "Read only", "ask": "Ask first", "allow": "Allow"}
MODE_TEXT = {
    "read_only": "Nothing can be changed. Web pages still ask you.",
    "ask": "You're asked before any change or new web page.",
    "allow": "Changes and web pages go ahead without asking.",
}
CALL_ICON = {"ok": "checkmark", "error": "exclamationmark", "blocked": "hand.raised", "denied": "xmark"}
CALL_TEXT = {"blocked": "Stopped by your settings", "denied": "You said no", "error": "Didn't work"}


# ------------------------------------------------------------------ data

def setup_state(cfg: dict, connected: bool, worked: bool) -> dict | None:
    """The first-run steps still showing, or None."""
    if not option("setup", cfg=cfg):
        return None
    return {"connected": connected, "chosen": option("setup_apps", cfg=cfg), "tried": worked}


def collect(http, service_of: dict[str, str], busy: dict[str, str]) -> dict:
    """Everything the panel shows, as plain data (also used to tell whether a redraw is needed)."""
    cfg = load_config()
    last_used, seen = activity.service_last_used(), activity.clients_last_seen()
    tools: dict[str, list[str]] = {}
    for tool, key in service_of.items():
        tools.setdefault(key, []).append(tool)
    apps = []
    for s in SERVICES:
        if visible(s, cfg):
            state, text, button = status(s, cfg, last_used)
            if s.key in busy:
                state, text, button = "busy", busy[s.key], None
            apps.append({"key": s.key, "name": s.label, "icon": s.icon, "about": s.note, "state": state, "text": text,
                         "button": button, "tools": sorted(tools.get(s.key, []))})
    ai = [{"key": c.key, "name": c.label, "state": st, "text": text}
          for c in clients.CLIENTS for st, text in [clients.status(c, seen)]]
    problem = None
    if http.error == "port":
        problem = {"title": f"Port {http.port} is taken",
                   "text": f"Another program, perhaps a second copy of {NAME}, is using the connection AI apps need. "
                           "Quit it, then restart."}
    elif http.error:
        problem = {"title": f"{NAME} stopped working", "text": "Restart it to let AI apps connect again."}
    calls = activity.recent_calls(4)
    return {
        "paused": option("paused", cfg=cfg), "running": bool(http.running), "problem": problem, "mode": mode(cfg),
        "apps": apps, "ai": ai, "today": activity.today_summary()["calls"],
        "setup": setup_state(cfg, any(a["state"] in ("active", "connected") for a in ai), any(c["status"] == "ok" for c in calls)),
        "calls": [{"text": phrases.activity_line(c["tool"], c["status"]), "status": c["status"], "by": c["client"],
                   "ago": activity.ago(c["ts"])} for c in calls],
    }


# ------------------------------------------------------------------ the panel

class Panel:
    def __init__(self, target, actions):
        self.c = Controls(target)
        self.a = actions  # the app delegate, which has the action methods
        self.more_apps = False
        self.max_scroll = MAX_SCROLL
        self.signature = None
        self.body = None

        self.header = stack(H, 0)
        fixed(self.header, WIDTH)

        self.scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, 300))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setAutohidesScrollers_(True)
        self.scroll.setDrawsBackground_(False)
        self.scroll.setBorderType_(0)
        fixed(self.scroll, WIDTH)
        self.scroll_h = self.scroll.heightAnchor().constraintEqualToConstant_(300)
        self.scroll_h.setActive_(True)
        self.doc = Flipped.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, 300))
        self.doc.setTranslatesAutoresizingMaskIntoConstraints_(False)
        self.scroll.setDocumentView_(self.doc)
        clip = self.scroll.contentView()
        for anchor in ("leadingAnchor", "trailingAnchor", "topAnchor"):
            getattr(self.doc, anchor)().constraintEqualToAnchor_(getattr(clip, anchor)()).setActive_(True)

        self.hint = label("", 12, color=GREY, wrap=CARD_W)
        self.hint_row = stack(H, 0, [self.hint], insets=(0, PAD, 0, PAD))
        self.hint_row.setHidden_(True)
        gear = NSButton.buttonWithTitle_image_target_action_("Settings", symbol("gearshape", 12, 0.3), None, None)
        gear.setBordered_(False)
        gear.setImagePosition_(2)
        gear.setFont_(NSFont.systemFontOfSize_weight_(12.5, 0.2))
        gear.setContentTintColor_(GREY)
        self.c._wire(gear, lambda sender: self.a.settings_menu(sender), None)
        self.persistent = len(self.c.callbacks)  # these survive redraws
        footer = fixed(stack(H, 8, [gear, spacer()], CENTER_Y, (9, PAD, 11, PAD)), WIDTH)

        self.view = stack(V, 0, [self.header, line(WIDTH), self.scroll, self.hint_row, line(WIDTH), footer], LEADING)
        self.view.setCustomSpacing_afterView_(8, self.scroll)
        self.view.setCustomSpacing_afterView_(9, self.hint_row)
        fixed(self.view, WIDTH)

    # --- parts

    def _header(self, d: dict):
        on = [a for a in d["apps"] if a["state"] in ("idle", "in_use", "busy")]
        text = ("AI apps can't connect" if d["problem"] else "Paused. AI apps can't use anything." if d["paused"]
                else f"On. AI apps can use {len(on)} of your apps." if d["running"] else "Starting")
        texts = stack(V, 1, [label(NAME, 15, 0.5), label(text, 12, color=GREY)], LEADING)
        views = [picture(logo(30), 30), texts, spacer()]
        if not d["problem"]:
            views.append(self.c.switch(not d["paused"], lambda _s: self.a.toggle_pause(), f"Let AI apps use {NAME}"))
        return fixed(stack(H, 10, views, CENTER_Y, (12, PAD, 11, PAD + 2)), WIDTH)

    def _title(self, text: str, note: str = ""):
        t = label(text, 13, 0.45)
        t.setAccessibilityRole_("AXHeading")
        return fixed(stack(H, 6, [t, spacer(), *([label(note, 12, color=GREY)] if note else [])], CENTER_Y), CARD_W - 4)

    def _row(self, icon, name: str, right: str = "", under: str = "", under_color=None, controls=(), about: str = "", tight: bool = False):
        texts = [label(name, 13, 0.2)]
        if under:
            texts.append(label(under, 12, color=under_color if under_color is not None else GREY))
        col = stack(V, 1, texts, LEADING)
        views = [icon, col, spacer()]
        if right:
            r = label(right, 12, color=GREY)
            r.setContentCompressionResistancePriority_forOrientation_(500, H)
            views.append(r)
        pad = 6 if tight else 8
        row = roomy(stack(H, 9, [*views, *controls], CENTER_Y, (pad, ROW_PAD, pad, ROW_PAD)), col, pad)
        if about:
            row.setToolTip_(about)
        return fixed(row, CARD_W)

    def _notice(self, title: str, text: str, button):
        body = stack(V, 3, [label(title, 13, 0.4), label(text, 12, color=GREY, wrap=CARD_W - 60)], LEADING)
        body.addArrangedSubview_(button)
        body.setCustomSpacing_afterView_(8, body.arrangedSubviews()[1])
        row = stack(H, 10, [picture(symbol("exclamationmark.triangle.fill", 16, 0.2), 20, WARN), body], 3, (12, ROW_PAD, 12, ROW_PAD))
        return card([fixed(roomy(row, body, 12), CARD_W)])

    def _setup(self, d: dict) -> list:
        s = d["setup"]
        steps = [
            (s["connected"], "Connect an AI app", "Claude Desktop, Claude Code, Cursor or VS Code",
             ("Choose", lambda sender: self.a.choose_ai_menu(sender))),
            (s["chosen"], "Choose what it can use", "Switch apps on or off below. You can change this any time.",
             ("Done", lambda _s: self.a.setup_apps_done())),
            (s["tried"], "Ask it something", f"For example: {TRY_THIS}", ("Copy", lambda _s: self.a.copy_example())),
        ]
        now = next((i for i, x in enumerate(steps) if not x[0]), None)
        rows = []
        for i, (done, title, text, (button, act)) in enumerate(steps):
            icon = picture(symbol("checkmark.circle.fill" if done else f"{i + 1}.circle", 17, 0.2), 22, ACCENT if done or i == now else GREY)
            texts = stack(V, 1, [label(title, 13, 0.3, color=None if done or i == now else GREY)], LEADING)
            if i == now:
                texts.addArrangedSubview_(label(text, 12, color=GREY, wrap=CARD_W - 140))
            t = label("Done", 12, color=GREY) if done else None
            end = [t] if t else [self.c.pill(button, act, f"{button}: {title}")] if i == now else []
            rows.append(fixed(roomy(stack(H, 9, [icon, texts, spacer(), *end], CENTER_Y, (9, ROW_PAD, 9, ROW_PAD)), texts, 9), CARD_W))
        end = self.c.link("Finish" if now is None else "Skip these steps", lambda _s: self.a.end_setup())
        head = self._title("Three steps to start")
        head.addArrangedSubview_(end)
        return [head, card(rows, ROW_PAD + 31)]

    def _ai(self, d: dict) -> list:
        rows = []
        for a in d["ai"]:
            if a["state"] == "not_installed":
                continue
            k, name = a["key"], a["name"]
            on = a["state"] != "ready"
            icon = picture(symbol("checkmark.circle.fill" if on else "circle", 15, 0.2), 20, ACCENT if on else GREY)
            controls = [] if on else [self.c.pill("Connect", lambda _s, k=k: self.a.connect_client(k), f"Connect {name}")]
            controls.append(self.c.icon("ellipsis", lambda sender, k=k: self.a.client_menu(sender, k), f"Options for {name}"))
            rows.append(self._row(icon, name, a["text"] if on else "", controls=controls, tight=True))
        if not rows:
            rows.append(self._text("No AI app found on this Mac. Install Claude Desktop, Claude Code, Cursor or VS Code."))
        rows.append(self._link_row("Connect another app by hand", lambda _s: self.a.copy_details()))
        return [self._title("AI apps"), card(rows)]

    def _text(self, text: str):
        return fixed(stack(H, 0, [label(text, 12, color=GREY, wrap=CARD_W - 2 * ROW_PAD)], insets=(10, ROW_PAD, 10, ROW_PAD)), CARD_W)

    def _link_row(self, title: str, cb):
        return fixed(stack(H, 0, [self.c.link(title, cb), spacer()], CENTER_Y, (8, ROW_PAD, 9, ROW_PAD)), CARD_W)

    def _safety(self, d: dict) -> list:
        seg = NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_([MODE_TITLES[m] for m in MODES], 0, None, None)
        self.c._wire(seg, lambda sender: self.a.choose_mode(MODES[sender.selectedSegment()]), "When an AI app wants to change something")
        seg.setSegmentDistribution_(2)
        seg.setSelectedSegment_(MODES.index(d["mode"]))
        seg.setSelectedSegmentBezelColor_(FILL)
        fixed(seg, CARD_W - 2 * ROW_PAD)
        body = stack(V, 8, [seg, label(MODE_TEXT[d["mode"]], 12, color=GREY, wrap=CARD_W - 2 * ROW_PAD)], LEADING, (12, ROW_PAD, 11, ROW_PAD))
        return [self._title("When an AI app wants to change something"), card([fixed(body, CARD_W)])]

    def _apps(self, d: dict) -> list:
        order = {"needs": 0, "busy": 0}
        on = sorted((a for a in d["apps"] if a["state"] not in ("off", "not_installed")), key=lambda a: order.get(a["state"], 1))
        rest = [a for a in d["apps"] if a["state"] in ("off", "not_installed")]
        rows = [self._app(a) for a in on]
        if rest:
            if self.more_apps:
                rows += [self._app(a) for a in rest]
            rows.append(self._link_row("Hide the apps that are off" if self.more_apps else f"Show {len(rest)} more that are off",
                                       lambda _s: self.a.show_more_apps(not self.more_apps)))
        return [self._title("What AI apps can use"), card(rows, ROW_PAD + 29)]

    def _app(self, a: dict):
        k, name, state = a["key"], a["name"], a["state"]
        on = state not in ("off", "not_installed")
        icon = picture(symbol(a["icon"], 14, 0.2), 20, ACCENT if state in ("in_use", "busy") else GREY)
        controls = []
        if a["button"]:
            title, act = a["button"]
            controls.append(self.c.pill(title, lambda _s: self.a.fix(k, act), f"{title}: {name}"))
        if state != "not_installed":
            controls.append(self.c.icon("ellipsis", lambda sender: self.a.app_menu(sender, a), f"Options for {name}"))
            controls.append(self.c.switch(on, lambda _s: self.a.switch_app(k, not on), f"Let AI apps use {name}"))
        needs = state in ("needs", "busy")
        used = a["text"].removeprefix("Used ").capitalize() if state in ("in_use", "idle") and a["text"].startswith("Used") else ""
        return self._row(icon, name, used, a["text"] if needs else "",
                         WARN if state == "needs" else GREY, controls, a["about"], tight=True)

    def _latest(self, d: dict) -> list:
        rows = []
        for c in d["calls"]:
            icon = picture(symbol(CALL_ICON.get(c["status"], "exclamationmark"), 11, 0.4), 20, ACCENT if c["status"] == "ok" else GREY)
            why = CALL_TEXT.get(c["status"], "")
            rows.append(self._row(icon, c["text"], c["ago"], f"{why}. {c['by']}" if why else c["by"], tight=True))
        if not rows:
            rows.append(self._text(f"Nothing yet. Ask your AI app something like “{TRY_THIS}”"))
        return [self._title("What they did last", f"{d['today']} today" if d["today"] else ""), card(rows, ROW_PAD + 29)]

    # --- drawing

    def refresh(self, d: dict, force: bool = False) -> bool:
        """Redraw if anything changed. Returns True when it did."""
        sig = (json.dumps(d, sort_keys=True), self.more_apps)
        if sig == self.signature and not force:
            return False
        self.signature = sig
        y = self.scroll.contentView().bounds().origin.y
        del self.c.callbacks[self.persistent:]
        for v in list(self.header.arrangedSubviews()):
            v.removeFromSuperview()
        self.header.addArrangedSubview_(self._header(d))
        if self.body is not None:
            self.body.removeFromSuperview()
        parts = []
        if d["problem"]:
            parts.append([self._notice(d["problem"]["title"], d["problem"]["text"],
                                       self.c.pill("Restart", lambda _s: self.a.restart(), f"Restart {NAME}"))])
        if d["setup"]:
            parts.append(self._setup(d))
        connected = any(a["state"] in ("active", "connected") for a in d["ai"])
        ai, apps, safety = self._ai(d), self._apps(d), self._safety(d)
        parts += [safety, apps, ai] if connected else [ai, safety, apps]
        if not d["setup"] or d["calls"]:
            parts.append(self._latest(d))
        body = stack(V, 7, [v for p in parts for v in p], CENTER_X, (13, PAD, 6, PAD))
        for p in parts[:-1]:
            body.setCustomSpacing_afterView_(18, p[-1])
        self.doc.addSubview_(body)
        pin(body, self.doc)
        fixed(body, WIDTH)
        self.body = body
        body.layoutSubtreeIfNeeded()
        h = body.fittingSize().height
        self.scroll_h.setConstant_(min(h, self.max_scroll))
        self.doc.layoutSubtreeIfNeeded()
        self.scroll.contentView().scrollToPoint_(NSMakePoint(0, min(y, max(0, h - self.max_scroll))))
        self.scroll.reflectScrolledClipView_(self.scroll.contentView())
        return True

    def show_hint(self, text: str) -> None:
        self.hint.setStringValue_(text)
        self.hint_row.setHidden_(not text)


# ------------------------------------------------------------------ the question before a change

def question_text(ai_app: str, sentence: str, details: str) -> tuple[str, str]:
    minutes = int(APPROVAL_TIMEOUT // 60)
    return f"{ai_app} wants to {sentence}", f"{details}\n\nWithout an answer in {minutes} minutes, nothing happens.".strip()


def question_buttons(covers: str | None) -> tuple[str, ...]:
    return ("Don't allow", "Allow once", *((f"Allow {covers} for {server.GRANT_MINUTES} minutes",) if covers else ()))


def make_alert(title: str, text: str, buttons=("OK",), accessory=None, style: int = 1):
    a = NSAlert.alloc().init()
    a.setMessageText_(title)
    a.setInformativeText_(text)
    a.setAlertStyle_(style)
    a.setIcon_(logo(64))
    for b in buttons:
        a.addButtonWithTitle_(b)
    if accessory is not None:
        a.setAccessoryView_(accessory)
    a.layout()
    return a


# ------------------------------------------------------------------ app delegate

class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, _note):
        from .httpserver import HttpServer

        first_run = not CONFIG_PATH.exists()
        if first_run:
            save_config({"options": {"setup": True}})
        clients.clean_backups()
        use_app_icon()
        self.busy = {}
        self.http = HttpServer()
        self.http.start()
        self.service_of = self.http.mcp.service_of
        self.approval_lock = threading.Lock()
        server.APPROVER = self.approve

        self.panel = Panel(self, self)
        vc = NSViewController.alloc().init()
        vc.setView_(self.panel.view)
        self.popover = NSPopover.alloc().init()
        self.popover.setBehavior_(1)  # closes when you click elsewhere
        self.popover.setContentViewController_(vc)
        self.popover.setAnimates_(True)

        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(-1)
        b = self.item.button()
        b.setToolTip_(NAME)
        b.setAccessibilityLabel_(NAME)
        b.setTarget_(self)
        b.setAction_("togglePopover:")
        self.update_icon()
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(4.0, self, "tick:", None, True)
        if first_run or self.http.error:
            AppHelper.callLater(0.8, self.open_panel)

    # --- plumbing

    def invoke_(self, sender):
        try:
            self.panel.c.callbacks[sender.tag()](sender)
        except Exception as e:
            log.exception("a panel action failed")
            self.alert("That didn't work", str(e) if isinstance(e, (ToolError, RuntimeError)) else "Try again, or restart from Settings.")

    def tick_(self, _timer):
        if self.popover.isShown():
            self.refresh()

    @objc.python_method
    def refresh(self, force: bool = False) -> None:
        if self.panel.refresh(collect(self.http, self.service_of, self.busy), force):
            self.popover.setContentSize_(self.panel.view.fittingSize())
        self.update_icon()

    @objc.python_method
    def changed(self, hint: str = "") -> None:
        self.panel.show_hint(hint)
        self.refresh(force=True)

    @objc.python_method
    def open_panel(self) -> None:
        if not self.popover.isShown():
            self.togglePopover_(self.item.button())

    def togglePopover_(self, sender):
        if self.popover.isShown():
            self.popover.performClose_(sender)
            return
        self.panel.show_hint("")
        self.refresh(force=True)
        btn = self.item.button()
        self.popover.showRelativeToRect_ofView_preferredEdge_(btn.bounds(), btn, 1)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    @objc.python_method
    def update_icon(self) -> None:
        cfg = load_config()
        mono = option("monochrome_icon", cfg=cfg)
        img = symbol(STATUS_SYMBOL, 14, 0.0, None if mono else ACCENT)
        img.setTemplate_(mono)
        btn = self.item.button()
        btn.setImage_(img)
        btn.setAppearsDisabled_(option("paused", cfg=cfg))

    @objc.python_method
    def menu(self, sender, entries: list) -> None:
        m = self.build_menu(entries)
        m.popUpMenuPositioningItem_atLocation_inView_(None, NSMakePoint(0, sender.bounds().size.height + 4), sender)

    @objc.python_method
    def build_menu(self, entries: list):
        """entries: (title, callback[, checked]) | (title, [sub entries]) | ("hint", text) | None for a separator.
        A None callback makes a plain, disabled item."""
        m = NSMenu.alloc().init()
        m.setAutoenablesItems_(False)
        for e in entries:
            if e is None:
                m.addItem_(NSMenuItem.separatorItem())
                continue
            if e[0] == "hint":
                it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(e[1], None, "")
                it.setAttributedTitle_(NSAttributedString.alloc().initWithString_attributes_(
                    e[1], {"NSFont": NSFont.systemFontOfSize_(11), "NSColor": NSColor.secondaryLabelColor()}))
                it.setEnabled_(False)
                m.addItem_(it)
                continue
            title, cb = e[0], e[1]
            if isinstance(cb, list):
                it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
                it.setSubmenu_(self.build_menu(cb))
            else:
                it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "invoke:" if cb else None, "")
                it.setTarget_(self)
                it.setEnabled_(cb is not None)
                if cb:
                    it.setTag_(self.panel.c.register(cb))
                if len(e) > 2 and e[2]:
                    it.setState_(1)
            m.addItem_(it)
        return m

    @objc.python_method
    def alert(self, title: str, text: str, buttons=("OK",), accessory=None, style: int = 1, first=None) -> int:
        """Show a modal alert; returns the index of the button pressed (negative if it timed out)."""
        if self.popover.isShown():
            self.popover.performClose_(None)
        a = make_alert(title, text, buttons, accessory, style)
        if first is not None:
            a.window().setInitialFirstResponder_(first)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        return int(a.runModal()) - FIRST_BUTTON

    @objc.python_method
    def open_url(self, url: str) -> None:
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))

    @objc.python_method
    def open_privacy(self, anchor: str) -> None:
        self.open_url(f"x-apple.systempreferences:com.apple.preference.security?{anchor}")

    @objc.python_method
    def open_log(self) -> None:
        LOG.touch()
        subprocess.run(["open", "-a", "Console", str(LOG)])

    @objc.python_method
    def in_background(self, key: str, doing: str, work, done: str, failed: str) -> None:
        """Run work off the main thread while its row says what is happening."""
        if key in self.busy:
            return
        self.busy[key] = doing
        self.changed()

        def run():
            try:
                work()
                text = done
            except (ToolError, RuntimeError) as e:
                text = str(e)
            except Exception:
                log.exception("a background step failed")
                text = failed

            def finish():
                self.busy.pop(key, None)
                readiness._seen.clear()
                self.changed(text)

            AppHelper.callAfter(finish)

        threading.Thread(target=run, daemon=True).start()

    # --- first run

    @objc.python_method
    def choose_ai_menu(self, sender) -> None:
        entries = [(c.label, lambda _s, k=c.key: self.connect_client(k)) for c in clients.CLIENTS if clients.installed(c)]
        self.menu(sender, entries or [("hint", "Install one of these first, then come back")])

    @objc.python_method
    def setup_apps_done(self) -> None:
        set_option("setup_apps", True)
        self.changed()

    @objc.python_method
    def copy_example(self) -> None:
        subprocess.run(["pbcopy"], input=TRY_THIS, text=True)
        self.changed("Copied. Paste it into your AI app.")

    @objc.python_method
    def end_setup(self) -> None:
        cfg = load_config()
        for k in ("setup", "setup_apps"):
            cfg.get("options", {}).pop(k, None)
        save_config(cfg)
        self.changed("You're set. This panel is always in the menu bar.")

    # --- what AI apps can use

    @objc.python_method
    def show_more_apps(self, on: bool) -> None:
        self.panel.more_apps = on
        self.refresh(force=True)

    @objc.python_method
    def switch_app(self, key: str, on: bool) -> None:
        set_enabled(key, on)
        server.clear_grants()
        self.changed(f"{BY_KEY[key].label} is {'on' if on else 'off'}." + (" New conversations see it straight away." if on else ""))

    @objc.python_method
    def fix(self, key: str, action: str) -> None:
        """The button on a row that needs something."""
        s = BY_KEY[key]
        if action == "add_mail":
            self.add_mail_account()
        elif action == "connect":
            self.connect_todoist()
        elif action == "install":
            self.open_url(s.install_url)
        elif action == "install_browser":
            from .webauto import install_browser

            self.in_background(key, "Downloading its browser", install_browser, "The browser is ready.",
                               "The download didn't finish. Try again.")
        elif action == "ask_permission":
            def ask():
                if key == "contacts":
                    from .contacts import _get_store as grant
                else:
                    from .eventkit import store

                    grant = lambda: store(0 if key == "calendar" else 1)
                grant()

            self.in_background(key, "Waiting for your answer", ask, f"{NAME} can use {s.label}.", "macOS didn't allow it.")
        elif action == "open_permission":
            self.panel.show_hint(f"Turn on {NAME} in the list that opens. If it isn't there, add it with the + button.")
            self.open_privacy(s.permission)

    @objc.python_method
    def app_menu(self, sender, a: dict) -> None:
        key, s = a["key"], BY_KEY[a["key"]]
        cfg = load_config()
        looks = [t for t in a["tools"] if not changes(t)]
        alters = [t for t in a["tools"] if changes(t)]
        name = lambda t: (t.replace("_", " ").capitalize(), None)
        what = ([("hint", "Look")] + [name(t) for t in looks] if looks else []) + ([None] if looks and alters else []) \
            + ([("hint", "Change")] + [name(t) for t in alters] if alters else [])
        entries = [("What it can do", what)] if what else []
        if key == "mail":
            entries.append(("Add an account…", lambda _s: self.add_mail_account()))
            if Path("/Applications/Proton Mail Bridge.app").exists():
                entries.append(("Add a Proton account…", lambda _s: self.add_mail_account(proton=True)))
            accts = cfg.get("mail_accounts", [])
            if accts:
                entries.append(("Accounts", [(f"{x['name']} ({x.get('address', x['login'])})", None) for x in accts]))
        if key == "messages":
            entries.append(("Let it send texts too", lambda _s: self.toggle_option("allow_send_messages", "Sending texts"),
                            option("allow_send_messages", cfg=cfg)))
        if key == "web":
            entries.append(("Show saved sign-ins in Finder", lambda _s: subprocess.run(["open", str(self.browser_folder())])))
        if s.credential and has_credential(s):
            entries.append(("Sign out…", lambda _s: self.sign_out(key)))
        if s.permission:
            entries.append(("macOS permission…", lambda _s: self.open_privacy(s.permission)))
        if s.note:
            entries += [None, ("hint", s.note)]
        self.menu(sender, entries)

    @objc.python_method
    def browser_folder(self) -> Path:
        from .webauto import PROFILES

        PROFILES.mkdir(parents=True, exist_ok=True)
        return PROFILES

    @objc.python_method
    def sign_out(self, key: str) -> None:
        s = BY_KEY[key]
        if self.alert(f"Sign out of {s.label}?", "The saved token is deleted from this Mac.", ("Sign out", "Cancel")) == 0:
            delete_password(s.credential)
            self.changed(f"Signed out of {s.label}.")

    @objc.python_method
    def connect_todoist(self) -> None:
        field = NSSecureTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 300, 24))
        field.setPlaceholderString_("API token")
        while True:
            r = self.alert("Connect Todoist",
                           "Paste your personal API token from Todoist: Settings → Integrations → Developer. "
                           "It is stored in your login keychain.",
                           ("Connect", "Cancel", "Open Todoist settings"), field, first=field)
            if r != 2:
                break
            self.open_url("https://app.todoist.com/app/settings/integrations/developer")
        token = str(field.stringValue()).strip()
        if r != 0 or not token:
            return
        from .todoist import save_token

        save_token(token)
        set_enabled("todoist", True)
        self.changed("Todoist connected.")

    @objc.python_method
    def add_mail_account(self, proton: bool = False) -> None:
        def field(placeholder: str, value: str = "", secure: bool = False):
            f = (NSSecureTextField if secure else NSTextField).alloc().initWithFrame_(NSMakeRect(0, 0, 220, 22))
            f.setPlaceholderString_(placeholder)
            f.setStringValue_(value)
            return fixed(f, 220)

        fields = {
            "name": field("e.g. iCloud", "Proton" if proton else ""),
            "address": field("you@example.com"),
            "login": field("usually the address"),
            "password": field("app-specific or Bridge password", secure=True),
            "host": field("imap.mail.me.com", "127.0.0.1" if proton else ""),
            "port": field("993", "1143" if proton else "993"),
        }
        starttls = NSButton.checkboxWithTitle_target_action_("STARTTLS (Proton Mail Bridge)", None, None)
        starttls.setState_(1 if proton else 0)
        labels = {"name": "Name", "address": "Address", "login": "User name", "password": "Password",
                  "host": "Incoming server", "port": "Port"}
        grid = NSGridView.gridViewWithViews_([[label(labels[k] + ":", 12), v] for k, v in fields.items()]
                                             + [[NSView.alloc().init(), starttls]])
        grid.setRowSpacing_(6)
        grid.setFrameSize_(grid.fittingSize())
        text = ("Open Proton Mail Bridge, choose your account, and copy the IMAP username and password it shows "
                "(not your Proton password)." if proton else
                "Use an app-specific password (iCloud: account.apple.com → Sign-In and Security). "
                "Mail tools read, file and create drafts; they never send.")
        if self.alert("Add a mail account", text, ("Add", "Cancel"), grid,
                      first=fields["address"] if proton else fields["name"]) != 0:
            return
        v = {k: str(f.stringValue()).strip() for k, f in fields.items()}
        v["login"] = v["login"] or v["address"]
        if not all(v[k] for k in ("name", "address", "password", "host")) or not (v["port"] or "993").isdigit():
            self.alert("The account wasn't added", "It needs a name, address, password, server and a port number.")
            return
        service = f"deskdoer-mail-{v['name'].lower()}"
        save_password(service, v["login"], v["password"], f"{NAME} mail ({v['name']})")
        acct = {"name": v["name"], "host": v["host"], "port": int(v["port"] or 993), "login": v["login"],
                "address": v["address"], "keychain_service": service}
        if starttls.state():
            acct["security"] = "starttls"
        cfg = load_config()
        cfg["mail_accounts"] = [x for x in cfg.get("mail_accounts", []) if x["name"].lower() != v["name"].lower()] + [acct]
        save_config(cfg)
        self.changed(f"{v['name']} added. Checking that it can sign in.")

        def test():
            from .mail import _connect

            try:
                with _connect(acct):
                    pass
                msg = f"{v['name']} can sign in."
            except Exception:
                log.exception("a new mail account couldn't sign in")
                msg = f"{v['name']} couldn't sign in. Check the server, user name and password, then add it again."
            AppHelper.callAfter(self.panel.show_hint, msg)

        threading.Thread(target=test, daemon=True).start()

    # --- AI apps

    @objc.python_method
    def client(self, key: str):
        return next(c for c in clients.CLIENTS if c.key == key)

    @objc.python_method
    def connect_client(self, key: str) -> None:
        c = self.client(key)
        try:
            self.changed(clients.connect(c, self.http.url, self.http.token))
        except Exception as e:
            self.alert(f"{c.label} isn't connected", str(e) if isinstance(e, RuntimeError) else "Its settings couldn't be changed.")

    @objc.python_method
    def disconnect_client(self, key: str) -> None:
        c = self.client(key)
        try:
            self.changed(clients.disconnect(c))
        except Exception as e:
            self.alert(f"{c.label} is still connected", str(e) if isinstance(e, RuntimeError) else "Its settings couldn't be changed.")

    @objc.python_method
    def client_menu(self, sender, key: str) -> None:
        c = self.client(key)
        entries = []
        if clients.configured(c):
            entries += [("Connect again", lambda _s: self.connect_client(key)), (f"Disconnect {c.label}", lambda _s: self.disconnect_client(key))]
        if c.config and c.config.exists():
            entries.append(("Show its settings in Finder", lambda _s: subprocess.run(["open", "-R", str(c.config)])))
        self.menu(sender, entries or [("hint", "Nothing to change until it's connected")])

    @objc.python_method
    def copy_details(self) -> None:
        subprocess.run(["pbcopy"], input=f"URL: {self.http.url}\nHeader: Authorization: Bearer {self.http.token}", text=True)
        self.changed("Address and access key copied, for any AI app that supports MCP over HTTP. Keep the key private.")

    # --- asking first (approve() is called from the server's threads)

    @objc.python_method
    def approve(self, ai_app: str, sentence: str, details: str, covers: str | None) -> int:
        with self.approval_lock:  # one question at a time
            done = threading.Event()
            out = {"answer": server.DENY}

            def ask():
                try:
                    out["answer"] = self.ask_approval(ai_app, sentence, details, covers)
                finally:
                    done.set()

            AppHelper.callAfter(ask)
            done.wait(APPROVAL_TIMEOUT + 15)
            return out["answer"]

    @objc.python_method
    def ask_approval(self, ai_app: str, sentence: str, details: str, covers: str | None) -> int:
        timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(APPROVAL_TIMEOUT, self, "approvalTimedOut:", None, False)
        NSRunLoop.currentRunLoop().addTimer_forMode_(timer, NSModalPanelRunLoopMode)
        try:
            r = self.alert(*question_text(ai_app, sentence, details), question_buttons(covers))
        finally:
            timer.invalidate()
        return {1: server.ONCE, 2: server.GRANT}.get(r, server.DENY)

    def approvalTimedOut_(self, _timer):
        NSApplication.sharedApplication().abortModal()

    @objc.python_method
    def choose_mode(self, m: str) -> None:
        set_mode(m)
        server.clear_grants()
        self.changed()

    # --- settings

    @objc.python_method
    def settings_menu(self, sender) -> None:
        cfg = load_config()
        login = AGENT.exists()
        self.menu(sender, [
            ("Open at login", lambda _s: self.toggle_login_item(), login),
            ("Colour in the menu bar", lambda _s: self.toggle_option("monochrome_icon", ""), not option("monochrome_icon", cfg=cfg)),
            ("Show unfinished apps", lambda _s: self.toggle_option("beta_tools", ""), option("beta_tools", cfg=cfg)),
            None,
            ("Access key", [("Copy address and key", lambda _s: self.copy_details()),
                            ("Replace the key…", lambda _s: self.rotate_token())]),
            ("If something is wrong", [("Technical summary…", lambda _s: self.diagnostics()),
                                       ("Show the technical log", lambda _s: self.open_log()),
                                       ("Tell the developer…", lambda _s: self.open_url(f"{GITHUB}/issues/new"))]),
            ("Look for a new version…", lambda _s: self.check_updates()),
            None,
            ("How it works", lambda _s: self.open_url(f"{GITHUB}#readme")),
            (f"About {NAME}", lambda _s: self.about()),
            (f"Remove {NAME}…", lambda _s: self.uninstall()),
            None,
            ("Restart", lambda _s: self.restart()),
            (quit_title(login), lambda _s: NSApplication.sharedApplication().terminate_(None)),
        ])

    @objc.python_method
    def toggle_option(self, name: str, says: str) -> None:
        on = not option(name)
        set_option(name, on)
        self.changed(f"{says} is {'on' if on else 'off'}." if says else "")

    @objc.python_method
    def toggle_pause(self) -> None:
        set_option("paused", not option("paused"))
        server.clear_grants()
        self.changed()

    @objc.python_method
    def rotate_token(self) -> None:
        if self.alert("Replace the access key?", "The old key stops working. The AI apps connected here get the new one; "
                      "anything you connected by hand needs it too.", ("Replace it", "Cancel")) != 0:
            return
        failed: list[str] = []
        done = clients.reconnect_configured(self.http.url, self.http.rotate_token(), failed.append)
        text = f"Updated: {', '.join(done)}. Restart them to carry on." if done else "No AI app was connected."
        self.alert("The new key is in use", text + (f"\n\nConnect again by hand: {', '.join(failed)}." if failed else ""))
        self.refresh(force=True)

    @objc.python_method
    def toggle_login_item(self) -> None:
        if AGENT.exists():
            move_to_bin(AGENT)
            self.changed(f"{NAME} won't open at login.")
            return
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        AGENT.write_text(login_item(app_path()))
        self.changed(f"{NAME} opens at login.")

    @objc.python_method
    def about(self) -> None:
        self.alert(NAME, f"Version {version()}\n\nLets AI apps use the apps on this Mac, as far as you allow. Only programs on "
                   "this Mac that have the access key can reach it. There is no account and nothing is collected.\n\n"
                   f"Web pages, weather, stocks, mail and Todoist go straight to those services.\n\n{GITHUB}")

    @objc.python_method
    def diagnostics(self) -> None:
        text = diagnostics_text(self.http)
        tv = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, 440, 300))
        tv.setString_(text)
        tv.setEditable_(False)
        tv.setFont_(NSFont.monospacedSystemFontOfSize_weight_(10.5, 0))
        sv = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, 440, 300))
        sv.setHasVerticalScroller_(True)
        sv.setBorderType_(2)
        sv.setDocumentView_(tv)
        if self.alert("Technical summary", "It stays on this Mac unless you copy and share it.", ("Close", "Copy"), sv) == 1:
            subprocess.run(["pbcopy"], input=text, text=True)

    @objc.python_method
    def check_updates(self) -> None:
        self.panel.show_hint("Looking for a new version")

        def work():
            try:
                found = new_version()
            except Exception:
                log.exception("the update check failed")
                AppHelper.callAfter(self.changed, "Couldn't reach GitHub. Try again later.")
                return
            AppHelper.callAfter(self.updates_found, found)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def updates_found(self, found: dict | None) -> None:
        if not found:
            self.changed(f"You have the newest version ({version()}).")
            return
        if "url" in found:
            if self.alert(f"{NAME} {found['version']} is out", f"You have {version()}. Download it, then run its install script again. "
                          "Your settings stay.", ("Open the download page", "Later")) == 0:
                self.open_url(found["url"])
            return
        if self.alert("There's a newer version", f"{found['changes'][:800]}\n\nUpdate and restart now?", ("Update", "Later")) != 0:
            return
        uv = shutil.which("uv", path=TOOL_PATH)
        r = git("pull", "--ff-only")
        if r.returncode == 0 and uv:
            r = subprocess.run([uv, "sync"], cwd=REPO, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            self.alert("The update didn't work", (r.stderr or r.stdout).strip()[:600])
            return
        self.restart()

    @objc.python_method
    def restart(self) -> None:
        subprocess.Popen(["/bin/sh", "-c", 'sleep 1; /usr/bin/open -n "$0"', app_path()], start_new_session=True)
        NSApplication.sharedApplication().terminate_(None)

    @objc.python_method
    def uninstall(self) -> None:
        wipe = NSButton.checkboxWithTitle_target_action_("Also remove settings, saved passwords and browser sign-ins", None, None)
        wipe.sizeToFit()
        if self.alert(f"Remove {NAME}?", "Your AI apps are disconnected and the app goes to the Bin.", ("Remove", "Cancel"), wipe, style=0) != 0:
            return
        self.alert(f"{NAME} is removed", "\n".join(uninstall.run(bool(wipe.state()))))
        NSApplication.sharedApplication().terminate_(None)


# ------------------------------------------------------------------ helpers

def quit_title(opens_at_login: bool) -> str:
    return "Quit (opens again at login)" if opens_at_login else "Quit"


def login_item(app: str) -> str:
    from xml.sax.saxutils import escape

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.deskdoer</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-a</string><string>{escape(app)}</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
"""


def use_app_icon() -> None:
    """The process is Python, so without this alerts show Python's icon."""
    for p in (REPO / "app/AppIcon.icns", Path(app_path()) / "Contents/Resources/AppIcon.icns"):
        icon = NSImage.alloc().initWithContentsOfFile_(str(p)) if p.exists() else None
        if icon is not None:
            NSApplication.sharedApplication().setApplicationIconImage_(icon)
            break
    NSProcessInfo.processInfo().setProcessName_(NAME)


def app_path() -> str:
    for p in (Path.home() / "Applications/Deskdoer.app", Path("/Applications/Deskdoer.app")):
        if p.exists():
            return str(p)
    return str(Path.home() / "Applications/Deskdoer.app")


def _pkg_version(name: str) -> str:
    from importlib.metadata import version as v

    try:
        return v(name)
    except Exception:
        return "?"


def from_source() -> bool:
    return (REPO / ".git").exists()


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, timeout=120,
                          env={**os.environ, "PATH": TOOL_PATH, "GIT_TERMINAL_PROMPT": "0"})


def version() -> str:
    commit = git("rev-parse", "--short", "HEAD").stdout.strip() if from_source() else ""
    return _pkg_version("deskdoer") + (f" ({commit})" if commit else "")


def _numbers(v: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", v)[:3])


def new_version() -> dict | None:
    """What an update would bring: {"changes"} when running from a git copy, {"version", "url"} for a release, or None."""
    if from_source():
        if git("fetch", "--quiet").returncode != 0:
            raise RuntimeError("fetch failed")
        if not int(git("rev-list", "--count", "HEAD..@{u}").stdout.strip() or 0):
            return None
        return {"changes": git("log", "--format=• %s", "HEAD..@{u}").stdout.strip()}
    req = urllib.request.Request(RELEASES, headers={"Accept": "application/vnd.github+json", "User-Agent": NAME})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            latest = str(json.load(r).get("tag_name", ""))
    except urllib.error.HTTPError as e:
        if e.code == 404:  # nothing released yet
            return None
        raise
    if _numbers(latest) <= _numbers(_pkg_version("deskdoer")):
        return None
    return {"version": latest.lstrip("v"), "url": f"{GITHUB}/releases/latest"}


def diagnostics_text(http) -> str:
    cfg = load_config()
    last, seen = activity.service_last_used(), activity.clients_last_seen()
    lines = [
        f"{NAME} {version()}",
        f"macOS {platform.mac_ver()[0]} ({platform.machine()}), Python {platform.python_version()}, mcp {_pkg_version('mcp')}",
        f"Server: {'running' if http.running else 'not running'} on port {http.port}" + (f" ({http.error})" if http.error else ""),
        f"Safety: {MODE_TITLES[mode(cfg)]}" + (", paused" if option("paused", cfg=cfg) else ""),
        f"Opens at login: {'yes' if AGENT.exists() else 'no'}",
        f"Browser: {'ready' if readiness.browser_installed() else 'not downloaded'}",
        f"Mail accounts: {len(cfg.get('mail_accounts', []))}",
        "", "macOS permissions:",
        *[f"  {readiness.PERMISSION_NAMES[k]} for {BY_KEY[k].label}: {readiness.permission(k)}" for k in readiness.CHECKS],
        "", "Apps:", *[f"  {s.label}: {status(s, cfg, last)[1]}" for s in SERVICES],
        "", "AI apps:", *[f"  {c.label}: {clients.status(c, seen)[1]}" for c in clients.CLIENTS],
        "", "End of the technical log:",
    ]
    if LOG.exists():
        lines += LOG.read_text(errors="replace").splitlines()[-25:]
    return "\n".join(lines)


# ------------------------------------------------------------------ entry point

def check() -> int:
    """Used by the installer: start the server for a moment on a free port, without a menu bar icon."""
    import socket
    import time

    from .httpserver import HttpServer

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    http = HttpServer(port)
    http.start()
    for _ in range(80):
        if http.running or http.error:
            break
        time.sleep(0.1)
    return 0 if http.running else 1


def main() -> None:
    safelog.start()
    if os.environ.get("DESKDOER_CHECK"):
        raise SystemExit(check())
    log.info("menu bar app starting")
    activity.scrub()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(1)  # accessory: no Dock icon
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()
