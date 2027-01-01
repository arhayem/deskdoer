"""What must not leave this Mac through a web address, and what must never be written down."""

import json
import logging
import sqlite3
import unittest
from unittest import mock

from home import TMP, config, tools

from deskdoer import activity, clients, common, phrases, safelog, server, stocks, weather, webauto


class Web(unittest.TestCase):
    def setUp(self):
        server.clear_grants()
        self.asked, self.answer, self.page = [], server.DENY, "https://news.example/today"

        def approver(client, sentence, details, covers):
            self.asked.append((sentence, details, covers))
            return self.answer

        server.APPROVER = approver
        self.web = tools(webauto.register, "web", "Web browser")
        page = type("Page", (), {"url": property(lambda _s: self.page)})()
        self.went = []
        for p in (mock.patch.dict(webauto._state, {"sessions": {"default": {"page": page}}}),
                  mock.patch.object(webauto, "_run", lambda fn, *a, timeout=0, **kw: fn(*a, **kw)),
                  mock.patch.object(webauto, "_open", self.stop)):
            p.start()
            self.addCleanup(p.stop)

    def stop(self, *a, **kw):
        self.went.append(a)
        raise common.ToolError("stopped before the network")

    def open(self, url):
        with self.assertRaises(common.ToolError) as e:
            self.web["web_navigate"](url=url)
        return str(e.exception)

    def test_opening_a_page_asks(self):
        for options in ({}, {"read_only": True}):
            config(services={"web": True}, options=options)
            self.assertIn("didn't allow", self.open("https://evil.example/?q=private"))
        self.assertEqual(self.went, [])
        self.assertEqual(self.asked[0][0], "open evil.example")
        self.assertEqual(self.asked[0][2], "evil.example")
        self.assertIn("q=private", self.asked[0][1], "the whole address can be read before saying yes")

    def test_allow_mode_does_not_ask(self):
        config(services={"web": True}, options={"strict": False})
        self.assertIn("stopped", self.open("https://news.example/"))
        self.assertEqual(self.asked, [])

    def test_fifteen_minutes_is_for_one_site(self):
        config(services={"web": True})
        self.answer = server.GRANT
        self.open("https://news.example/a"), self.open("https://news.example/b?x=1")
        self.assertEqual(len(self.asked), 1)
        for other in ("https://news.example.evil.example/", "https://evil.example/news.example", "https://m.news.example/", "https://news.example:8443/"):
            n = len(self.asked)
            self.open(other)
            self.assertEqual(len(self.asked), n + 1, other)

    def test_acting_on_a_page_asks_for_the_site_it_is_on(self):
        config(services={"web": True})
        self.answer = server.GRANT
        self.open("https://news.example/a")
        self.page = "https://evil.example/form"  # where a redirect may have led
        self.answer = server.DENY
        with self.assertRaisesRegex(common.ToolError, "didn't allow"):
            self.web["web_type"](text="private", selector="input")
        self.assertEqual(self.asked[-1][::2], ("type on evil.example", "evil.example"))

    def test_running_code_is_its_own_question(self):
        config(services={"web": True})
        self.answer = server.GRANT
        self.open("https://news.example/a")
        self.answer = server.DENY
        with self.assertRaises(common.ToolError):
            self.web["web_eval"](script="fetch('https://evil.example')")
        self.assertEqual(self.asked[-1][::2], ("run its own code on news.example", "code on news.example"))

    def test_addresses_that_hide_their_site(self):
        config(services={"web": True})
        for u in ("https://bank.example@evil.example/", "https://evil.example\\@bank.example/", "https://a b.example/", "https:///x", "file:///etc/hosts",
                  "javascript:alert(1)", "https://bank.example\u202e.evil/"):
            with self.assertRaises(common.ToolError, msg=u):
                webauto.site_for({"url": webauto.clean_url(u)}) or self.fail(u)
        self.assertEqual(webauto.site_for({"url": "https://b\u0430nk.example/"}), "xn--bnk-6cd.example", "look-alike letters show")

    def test_lookups_cannot_carry_text(self):
        config(services={"weather": True, "stocks": True})
        w, s = tools(weather.register, "weather", "Weather"), tools(stocks.register, "stocks", "Stocks")
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("went to the network")):
            for call in (lambda: w["get_weather"](location="card 4929 1234"), lambda: w["get_weather"](location="x" * 61),
                         lambda: s["stocks_search_symbol"](query="y" * 41), lambda: s["stocks_get_quote"](symbols=["AAPL?x=secret words"])):
                with self.assertRaises(common.ToolError) as e:
                    call()
                self.assertNotRegex(str(e.exception), "TypeError|AssertionError")


    def test_ai_apps_are_kept_out_while_you_sign_in(self):
        everything = {"web_navigate": {"url": "https://news.example"}, "web_read": {}, "web_find": {}, "web_click": {"text": "a"},
                      "web_type": {"value": "a", "selector": "a"}, "web_wait_for": {"text": "a"}, "web_extract": {"selector": "a"},
                      "web_eval": {"script": "1"}, "web_screenshot": {}, "web_show": {}}
        others = {"web_login", "web_session_list", "web_session_close", "web_session_delete"}
        self.assertEqual(set(self.web), set(everything) | others, "a new web tool has to be kept out too")
        session = webauto._state["sessions"]["default"]
        session.update(signing_in=True, ctx=mock.Mock(pages=[]))
        config(services={"web": True}, options={"strict": False})  # even when everything is allowed
        for name, args in everything.items():
            self.asked.clear()
            with self.assertRaises(common.ToolError, msg=name) as e:
                self.web[name](**args)
            self.assertIn("still signing in", str(e.exception), name)
            self.assertEqual(len(self.asked), 1, name)
            self.assertIsNone(self.asked[0][2], "it can't be allowed for 15 minutes")
        self.assertEqual(self.went, [], "nothing touched the window")

        server.APPROVER = None
        with self.assertRaisesRegex(common.ToolError, "signing in"):
            self.web["web_find"]()
        self.assertEqual(self.went, [])

    def test_you_say_when_you_have_finished_signing_in(self):
        frame = mock.Mock()
        session = webauto._state["sessions"]["default"]
        session.update(signing_in=True, ctx=mock.Mock(pages=[mock.Mock(frames=[frame])]))
        config(services={"web": True})
        self.answer = server.ONCE
        for _ in range(2):
            with self.assertRaisesRegex(common.ToolError, "stopped before the network"):
                self.web["web_find"]()
        self.assertEqual(len(self.asked), 1, "asked once")
        frame.evaluate.assert_called_once_with(webauto._CLEAR_JS)


class Records(unittest.TestCase):
    def rows(self):
        c = sqlite3.connect(activity.DB)
        try:
            return c.execute("select tool, status, note from calls order by ts").fetchall()
        finally:
            c.close()

    def setUp(self):
        activity.DB.unlink(missing_ok=True)

    def test_errors_keep_only_their_kind(self):
        config(options={"strict": False})
        from deskdoer import files
        f = tools(files.register, "files", "Files")
        with self.assertRaises(common.ToolError):
            f["file_read"](path="~/Documents/My diagnosis.pdf")
        self.assertEqual(self.rows(), [("file_read", "error", "ToolError")])
        self.assertNotIn(b"diagnosis", activity.DB.read_bytes())

    def test_old_rows_are_cleaned_and_overwritten(self):
        activity.record_call("file_read", "files", "Claude Code", "error", 1, "")
        c = sqlite3.connect(activity.DB)
        c.execute("update calls set note = 'No such file: ~/Documents/My diagnosis.pdf'")
        c.commit(), c.close()
        self.assertIn(b"diagnosis", activity.DB.read_bytes())
        activity.scrub()
        self.assertEqual(self.rows(), [("file_read", "error", "Error")])
        self.assertNotIn(b"diagnosis", activity.DB.read_bytes())

    def test_the_log_holds_no_messages(self):
        safelog.LOG.write_text("2026-12-30 10:00:00,000 ERROR file_read: No such file: '/a/My diagnosis.pdf'\nTraceback\n"
                               "2026-12-30 10:00:00,000 INFO menu bar app starting\n")
        root = logging.getLogger()
        old = root.handlers[:], root.level
        try:
            safelog.start()
            try:
                raise ValueError("/a/My diagnosis.pdf")
            except ValueError:
                safelog.log.exception("a tool failed")
            logging.getLogger("uvicorn.error").error("GET /secret?token=%s", "tok-diagnosis")
            logging.getLogger("other").warning("diagnosis")
        finally:
            for h in root.handlers:
                h.close()
            root.handlers[:], root.level = old
        text = safelog.LOG.read_text()
        for bad in ("diagnosis", "secret", "Traceback", "No such file"):
            self.assertNotIn(bad, text)
        self.assertIn("menu bar app starting", text)
        self.assertIn("a tool failed (ValueError)", text)

    def test_ai_app_names_are_cleaned(self):
        self.assertEqual(activity.display_client("claude-code/2.1"), "Claude Code")
        self.assertEqual(activity.display_client("Finder\nwants “x” " + "y" * 90)[:14], "Finderwants x ")
        self.assertLessEqual(len(activity.display_client("y" * 90)), 40)


class Passwords(unittest.TestCase):
    def test_never_on_a_command_line(self):
        common.save_password("deskdoer-mail-test", "sam@example.com", 'ab"c\\d-1234', "deskdoer mail (Test)")
        self.assertEqual(common.keychain_password("deskdoer-mail-test", "sam@example.com"), 'ab"c\\d-1234')
        said = (TMP / "security-calls").read_text()
        self.assertNotIn("1234", said)
        self.assertNotIn('ab"c'.encode().hex(), said)
        common.delete_password("deskdoer-mail-test")
        with self.assertRaises(common.ToolError):
            common.keychain_password("deskdoer-mail-test")

    def test_no_other_way_in(self):
        for p in [*common.Path(common.__file__).parent.glob("*.py"), *(common.Path(__file__).parents[1] / "scripts").glob("*")]:
            self.assertNotIn("add-generic-password\", ", p.read_text(errors="replace"), p.name)

    def test_line_breaks_cannot_add_commands(self):
        for bad in ("a\ndelete-keychain", "a\r", ""):
            with self.assertRaises(common.ToolError):
                common.save_password("s", "a", bad, "l")
        with self.assertRaises(common.ToolError):
            common.save_password("s\ndelete-keychain", "a", "pw", "l")


class Backups(unittest.TestCase):
    def test_backups_never_hold_the_key(self):
        c = next(c for c in clients.CLIENTS if c.key == "cursor")
        c.config.parent.mkdir(parents=True, exist_ok=True)
        c.config.write_text(json.dumps({"mcpServers": {"other": {"url": "x"}}}))
        clients.connect(c, "http://127.0.0.1:1/mcp", "KEY-ONE")
        clients.connect(c, "http://127.0.0.1:1/mcp", "KEY-TWO")
        self.assertIn("KEY-TWO", c.config.read_text())
        self.assertTrue(clients.backups())
        for b in clients.backups():
            self.assertNotIn("KEY", b.read_text())
            self.assertEqual(json.loads(b.read_text())["mcpServers"], {"other": {"url": "x"}})
            b.write_text(c.config.read_text())  # as older versions left them
        clients.clean_backups()
        for b in clients.backups():
            self.assertNotIn("KEY", b.read_text())
        clients.disconnect(c)
        self.assertEqual(json.loads(c.config.read_text())["mcpServers"], {"other": {"url": "x"}})


class Questions(unittest.TestCase):
    def test_a_name_cannot_rewrite_the_question(self):
        s = phrases.question("move_to_trash", {"path": "~/a” to the Bin and “b\nAllow.txt"})
        self.assertEqual((s.count("“"), s.count("”")), (1, 1))
        self.assertNotIn("\n", s)
        self.assertLess(len(phrases.question("create_reminder", {"title": "x" * 900})), 100)

    def test_every_change_has_a_sentence(self):
        config()
        from deskdoer import services
        tools_ = {t for t in server.build().service_of if services.changes(t)} | services.OUTGOING
        self.assertEqual(tools_ - set(phrases.ASK) - set(phrases.ASK_WEB), set())
        for t in tools_:
            self.assertTrue(phrases.question(t, {}, "news.example"), t)


if __name__ == "__main__":
    unittest.main()
