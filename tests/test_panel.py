"""The panel: what it says, what it needs, and that every button leads somewhere. Nothing is shown on screen."""

import re
import socket
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from home import CONFIG, HOME, TMP, config

import objc
from AppKit import NSApplication, NSButton, NSImageView, NSTextField
from deskdoer import activity, clients, menubar, phrases, readiness, server, services, uninstall
from deskdoer.httpserver import HttpServer

NSApplication.sharedApplication()
SERVICE_OF = server.build().service_of


def views(v):
    for s in v.subviews():
        yield s
        yield from views(s)


def texts(panel):
    return [str(v.stringValue()) for v in views(panel.view) if isinstance(v, NSTextField)]


def http(error=None, running=True):
    return SimpleNamespace(error=error, running=running, port=3418, url="http://127.0.0.1:3418/mcp", token="tok")


def ready(**changed):
    """Pretend every permission is given, except those named."""
    return mock.patch.object(readiness, "permission", lambda k: changed.get(k, readiness.ALLOWED))


class Panel(unittest.TestCase):
    def draw(self, h=None, cfg=None):
        config(**(cfg or {}))
        self.actions = mock.MagicMock()
        self.actions.invoke_ = None
        self.panel = menubar.Panel(None, self.actions)
        self.data = menubar.collect(h or http(), SERVICE_OF, {})
        self.panel.refresh(self.data)
        return texts(self.panel)

    def setUp(self):
        activity.DB.unlink(missing_ok=True)
        for c in clients.CLIENTS:
            if c.config:
                c.config.unlink(missing_ok=True)

    def order(self, seen, *names):
        at = [seen.index(n) for n in names]
        self.assertEqual(at, sorted(at), names)

    def test_ai_apps_come_first_until_one_is_connected(self):
        cursor = next(c for c in clients.CLIENTS if c.key == "cursor")
        with ready(), mock.patch.object(clients, "installed", lambda c: c.key in ("cursor", "claude_code")), \
                mock.patch.object(clients, "claude_cli", lambda: None):
            self.order(self.draw(), "AI apps", "When an AI app wants to change something", "What AI apps can use")
            cursor.config.parent.mkdir(parents=True, exist_ok=True)
            clients.connect(cursor, "http://127.0.0.1:1/mcp", "tok")
            seen = self.draw()
            self.order(seen, "When an AI app wants to change something", "What AI apps can use", "AI apps")
            self.assertNotIn("VS Code", seen, "only what's on this Mac")

    def test_everything_has_a_spoken_name(self):
        with ready(notes=readiness.DENIED):
            self.draw(cfg={"options": {"setup": True}, "services": {"web": True}})
        buttons = [v for v in views(self.panel.view) if isinstance(v, NSButton)]
        self.assertGreater(len(buttons), 15)
        for b in buttons:
            self.assertTrue(str(b.accessibilityLabel() or b.title()).strip(), b)
        for v in views(self.panel.view):
            if isinstance(v, NSImageView) and v.isAccessibilityElement():
                self.assertTrue(v.accessibilityLabel(), v)

    def test_every_control_leads_somewhere(self):
        with ready(notes=readiness.DENIED):
            self.draw(cfg={"options": {"setup": True}, "services": {"web": True}})
            sender = mock.MagicMock()
            sender.selectedSegment.return_value = 0
            for cb in list(self.panel.c.callbacks):
                cb(sender)
        used = {str(c[0]) for c in self.actions.method_calls}
        for name in used | set(re.findall(r"self\.a\.(\w+)", Path(menubar.__file__).read_text())):
            self.assertTrue(hasattr(menubar.AppDelegate, name.split(".")[0]), name)

    def test_port_in_use(self):
        with ready():
            seen = self.draw(http("port", False))
        self.assertIn("Port 3418 is taken", seen)
        self.assertTrue(any(str(v.title()) == "Restart" for v in views(self.panel.view) if isinstance(v, NSButton)))
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            h = HttpServer(other.getsockname()[1])
            h.start()
            self.assertEqual((h.error, h.running), ("port", False))

    def test_paused(self):
        with ready():
            self.assertIn("Paused. AI apps can't use anything.", self.draw(cfg={"options": {"paused": True}}))

    def test_first_run_steps(self):
        with ready():
            self.assertIn("Three steps to start", self.draw(cfg={"options": {"setup": True}}))
            self.assertNotIn("Three steps to start", self.draw(), "never for someone who already has settings")

    def test_activity_never_claims_what_did_not_happen(self):
        for t in SERVICE_OF:
            for st in ("error", "blocked", "denied"):
                self.assertTrue(phrases.activity_line(t, st).startswith("Wanted to "), t)


class Needs(unittest.TestCase):
    def state(self, key, cfg):
        return services.status(services.BY_KEY[key], cfg, {})

    def test_nothing_is_ready_until_it_is(self):
        with ready(calendar=readiness.NOT_ASKED, notes=readiness.DENIED, messages=readiness.DENIED):
            on = {"services": {"web": True, "messages": True}}
            self.assertEqual(self.state("mail", on), ("needs", "No account yet", ("Add account", "add_mail")))
            self.assertEqual(self.state("web", on), ("needs", "Needs its browser", ("Download", "install_browser")))
            self.assertEqual(self.state("calendar", on)[2], ("Allow", "ask_permission"))
            self.assertEqual(self.state("notes", on)[1:], ("Needs Automation", ("Allow", "open_permission")))
            self.assertEqual(self.state("messages", on)[1:], ("Needs Full Disk Access", ("Allow", "open_permission")))
            self.assertEqual(self.state("files", on)[0], "idle")
            self.assertEqual(self.state("web", {})[0], "off")

    def test_the_browser_counts_once_it_is_complete(self):
        root = HOME / "Library/Caches/ms-playwright"
        self.assertFalse(readiness.browser_installed())
        for f in readiness._browser_folders():
            (root / f).mkdir(parents=True)
        self.assertFalse(readiness.browser_installed(), "a broken download isn't ready")
        for f in readiness._browser_folders():
            (root / f / "INSTALLATION_COMPLETE").touch()
        self.assertTrue(readiness.browser_installed())
        for f in readiness._browser_folders():
            (root / f / "INSTALLATION_COMPLETE").unlink()


class Settings(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(services.mode({}), "ask")
        self.assertEqual(services.mode({"options": {"strict": False}}), "allow")
        self.assertEqual(services.mode({"options": {"strict": False, "read_only": True}}), "read_only")
        config(services={"web": True})
        for m in services.MODES:
            services.set_mode(m)
            self.assertEqual(services.mode(), m)
        self.assertTrue(services.enabled("web"), "other choices stay")

    def test_quit_tells_the_truth(self):
        self.assertEqual(menubar.quit_title(False), "Quit")
        self.assertIn("login", menubar.quit_title(True))

    def test_question_buttons(self):
        self.assertEqual(menubar.question_buttons(None), ("Don't allow", "Allow once"))
        self.assertEqual(menubar.question_buttons("news.example")[2], "Allow news.example for 15 minutes")
        fake = SimpleNamespace()
        for pressed, want in ((0, server.DENY), (1, server.ONCE), (2, server.GRANT), (-1000, server.DENY), (-2001, server.DENY)):
            fake.alert = lambda *a, r=pressed: r
            ask = menubar.AppDelegate.ask_approval
            self.assertEqual(getattr(ask, "callable", ask)(fake, "Claude Code", "save a file", "Path: a", "changes in Files"), want)

    def test_versions(self):
        self.assertGreater(menubar._numbers("v0.10.0"), menubar._numbers("0.9.3"))


class Menus(unittest.TestCase):
    def test_menus_open_with_every_app(self):
        config(services={"web": True, "messages": True, "todoist": True}, options={"beta_tools": True},
               mail_accounts=[{"name": "Test", "login": "sam", "address": "sam@example.com"}])
        built = {}

        class Quiet(menubar.AppDelegate):  # builds menus without opening them
            @objc.python_method
            def menu(self, sender, entries):
                built[sender] = self.build_menu(entries)

        d = Quiet.alloc().init()
        d.panel, d.http, d.busy, d.service_of = menubar.Panel(None, d), http(), {}, SERVICE_OF
        with ready():
            d.settings_menu("settings")
            d.choose_ai_menu("ai")
            for a in menubar.collect(d.http, SERVICE_OF, {})["apps"]:
                d.app_menu(a["key"], a)
            for c in clients.CLIENTS:
                d.client_menu(c.key, c.key)
        titles = [str(i.title()) for i in built["settings"].itemArray()]
        self.assertIn("Quit", titles, "no promise to come back when it doesn't open at login")
        self.assertIn("Add an account…", [str(i.title()) for i in built["mail"].itemArray()])
        self.assertTrue(all(m.numberOfItems() for m in built.values()))
        said = menubar.diagnostics_text(d.http)
        self.assertNotIn("sam", said)
        self.assertNotIn("tok", said.replace("token", ""))


class Uninstall(unittest.TestCase):
    def test_keeps_or_removes_your_settings(self):
        config(mail_accounts=[{"name": "Test", "keychain_service": "deskdoer-mail-test"}])
        uninstall.AGENT.write_text("x")
        uninstall.RUNTIME.mkdir(parents=True, exist_ok=True)
        bin_ = TMP / "bin"
        bin_.mkdir()
        moved, forgotten = [], []
        apps = (HOME / "Applications/Deskdoer.app",)
        with mock.patch.object(uninstall, "move_to_bin", lambda p: moved.append(p)), \
                mock.patch.object(uninstall, "delete_password", forgotten.append), mock.patch.object(uninstall, "APPS", apps):
            uninstall.run(False)
            self.assertNotIn(CONFIG.parent, moved)
            self.assertEqual(moved[-2:], [apps[0], uninstall.RUNTIME])
            self.assertIn(uninstall.AGENT, moved)
            self.assertEqual(forgotten, [])
            uninstall.run(True)
        self.assertIn(CONFIG.parent, moved)
        self.assertIn("deskdoer-mail-test", forgotten)
        for p in moved:
            self.assertTrue(p.is_relative_to(HOME), p)


class Restarting(unittest.TestCase):
    def test_check_starts_and_reports(self):
        config()
        t = time.monotonic()
        self.assertEqual(menubar.check(), 0)
        self.assertLess(time.monotonic() - t, 9)


if __name__ == "__main__":
    unittest.main()
