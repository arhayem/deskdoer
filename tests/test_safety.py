"""What an AI client must not be able to do. Run: .venv/bin/python -m unittest discover tests

Uses a made-up home folder, so your own files, settings and running copy are never touched.
"""

import threading
import unittest
from email.message import EmailMessage
from pathlib import Path

from home import CONFIG, HOME, config, tools

from deskdoer import common, mail, server, services


class Paths(unittest.TestCase):
    def refused(self, p, **kw):
        with self.assertRaises(common.ToolError, msg=p):
            common.safe_path(p, **kw)

    def test_off_limits(self):
        for p in ("~/.config/deskdoer/config.json", "~/.CONFIG/deskdoer/config.json", "~/.ssh/id", "~/.zshrc", "~/.claude.json",
                  "~/Library/LaunchAgents/x.plist", "~/library/launchagents/x.plist", "~/Library", "~/LIBRARY/Keychains",
                  "~/Documents/link/id", "~/Documents/../.ssh/id", "~/Documents/Work/.git/hooks/pre-commit",
                  "/etc/hosts", "/Users/Shared/x", "/Volumes/Backup/Users/sam/Library/Keychains/x", "/Volumes/Backup/Users/sam/.ssh/id"):
            self.refused(p)
            self.refused(p, write=True)

    def test_deskdoer_itself(self):
        src = Path(common.__file__)
        common.OWN_CODE = (HOME / "Documents/Work", *common.OWN_CODE[1:])
        try:
            for p in ("~/Documents/Work", "~/Documents/Work/a.py", "~/documents/work/a.py", "~/Documents", "~/Applications/Deskdoer.app",
                      "~/Applications", "~/Applications/Deskdoer.app/Contents/x", "~/Applications/Other.app/Contents/x", "~", "/Volumes/Stick"):
                self.refused(p, write=True)
            common.safe_path("~/Documents/Work/a.py")  # reading is fine
        finally:
            common.OWN_CODE = (src.resolve().parents[2], *common.OWN_CODE[1:])

    def test_everyday_paths_work(self):
        for p in ("~/Documents/note.txt", "~/Desktop/new.txt", "~/Library/Mobile Documents/com~apple~CloudDocs/a.txt",
                  "~/Library/CloudStorage/Drive/a.txt", "/Volumes/files/Home Project/Log.md", "/tmp/a.txt", "~/Applications/Other.app"):
            common.safe_path(p, write=True)
        common.safe_path("~")


class Policy(unittest.TestCase):
    def setUp(self):
        server.clear_grants()
        self.asked = []
        self.answer = server.DENY

        def approver(client, sentence, details, covers):
            self.asked.append((sentence, details, covers))
            return self.answer

        server.APPROVER = approver
        from deskdoer import files, system
        self.files = tools(files.register, "files", "Files")
        self.system = tools(system.register_system, "system", "Screenshots and time")
        self.mail = tools(mail.register, "mail", "Mail")

    def test_every_tool_is_sorted(self):
        config()
        known = set(server.build().service_of)
        self.assertGreater(len(known), 60)
        self.assertEqual(services.READ_TOOLS - known, set(), "listed as read-only but doesn't exist")
        for t in ("save_attachment", "screenshot_capture", "file_write", "create_draft", "web_click", "web_eval", "some_new_tool"):
            self.assertTrue(services.changes(t), t)
        self.assertTrue(services.changes("web_screenshot", {"save_to": "~/a.png"}))
        self.assertFalse(services.changes("web_screenshot", {"save_to": None}))

    def test_new_install_is_careful(self):
        self.assertTrue(services.option("strict", cfg={}))
        self.assertFalse(services.option("read_only", cfg={}))
        self.assertFalse(services.enabled("web", {}))
        self.assertFalse(services.enabled("shortcuts", {}))
        self.assertFalse(services.option("strict", cfg={"options": {"strict": False}}), "your own choice wins")

    def test_read_only_blocks_saving(self):
        config(options={"read_only": True})
        for call in (lambda: self.mail["save_attachment"](email_id="a:b:1", index=0), lambda: self.system["screenshot_capture"](),
                     lambda: self.files["file_write"](path="~/Desktop/a.txt", text="x")):
            with self.assertRaisesRegex(common.ToolError, "Read only"):
                call()
        self.assertEqual(self.files["file_read"](path="~/Documents/note.txt")["text"], "hello")
        self.assertEqual(self.asked, [])

    def test_strict_asks(self):
        config()
        w = lambda n: self.files["file_write"](path=f"~/Desktop/{n}.txt", text="x")
        with self.assertRaisesRegex(common.ToolError, "didn't allow"):
            w("no")
        self.assertFalse((HOME / "Desktop/no.txt").exists())
        self.answer = server.ONCE
        w("one"), w("two")
        self.assertEqual(len(self.asked), 3)
        self.answer = server.GRANT
        w("three"), w("four"), w("five")
        self.assertEqual(len(self.asked), 4, "allowed for a while")
        self.files["move_to_trash"]  # deletions ask every time
        self.answer = server.DENY
        with self.assertRaises(common.ToolError):
            self.files["move_to_trash"](path="~/Desktop/one.txt")
        self.assertEqual(self.asked[-1][::2], ("move “one.txt” to the Bin", None))
        with self.assertRaises(common.ToolError):
            self.system["screenshot_capture"]()  # another app, so its own question
        server.clear_grants()
        with self.assertRaises(common.ToolError):
            w("six")

    def test_no_one_to_ask_means_no(self):
        config()
        server.APPROVER = None
        with self.assertRaises(common.ToolError):
            self.files["file_write"](path="~/Desktop/a.txt", text="x")

    def test_waiting_calls_use_the_answer(self):
        config()
        self.answer = server.GRANT
        ts = [threading.Thread(target=self.files["file_write"], kwargs={"path": f"~/Desktop/t{i}.txt", "text": "x"}) for i in range(5)]
        [t.start() for t in ts], [t.join() for t in ts]
        self.assertEqual(len(self.asked), 1)

    def test_settings_are_out_of_reach(self):
        config(options={"strict": False}, http_token="tok")
        before = CONFIG.read_text()
        with self.assertRaises(common.ToolError):
            self.files["file_write"](path=str(CONFIG), text="{}", overwrite=True)
        with self.assertRaises(common.ToolError):
            self.files["file_read"](path=str(CONFIG))
        self.assertEqual(CONFIG.read_text(), before)

    def test_preview_hides_nothing(self):
        p = server._preview({"text": "x" * 5000, "path": "~/Desktop/run.command", "overwrite": True, "none": None, "odd": "a\u202eb\nc"})
        self.assertIn("Path: ~/Desktop/run.command", p)
        self.assertNotIn("\u202e", p)
        self.assertIn("(5000 characters)", p)
        self.assertLess(len(p), 600)

    def test_attachment_names(self):
        config(options={"strict": False})
        m = EmailMessage()
        m.set_content("hi")
        for n in (".zshrc", "../../.zshenv", "Report.pdf"):
            m.add_attachment(b"x", maintype="application", subtype="pdf", filename=n)
        old, oldp = mail._fetch_full, mail._parse_id
        mail._fetch_full, mail._parse_id = (lambda *a: m), (lambda i: ("a", "b", "1"))
        try:
            got = [Path(self.mail["save_attachment"](email_id="x", index=i, dest_dir="~")["saved_to"]).name for i in range(3)]
            with self.assertRaises(common.ToolError):
                self.mail["save_attachment"](email_id="x", index=2, dest_dir="~/Library/LaunchAgents")
        finally:
            mail._fetch_full, mail._parse_id = old, oldp
        self.assertEqual(got, ["zshrc", "zshenv", "Report.pdf"])
        self.assertFalse((HOME / ".zshrc").exists() or (HOME / ".zshenv").exists())


if __name__ == "__main__":
    unittest.main()
