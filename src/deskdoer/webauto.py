"""Web pages in Deskdoer's own Chromium sessions (separate profiles, never your everyday browser).

Each named session is a persistent Chrome profile under ~/.config/deskdoer/browser/<name>,
so logins survive restarts. Sessions run hidden (headless) unless shown with web_show or web_login.
All Playwright work happens on one dedicated thread, as its sync API requires.
"""

from __future__ import annotations

import functools
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mcp.server.mcpserver import Image

from .common import NAME, ToolError, move_to_bin, safe_path, unique_path

PROFILES = Path.home() / ".config/deskdoer/browser"
SHOTS = Path.home() / "Library/Caches/deskdoer/screenshots"
_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="deskdoer-web")
_state: dict[str, Any] = {"pw": None, "sessions": {}}  # name -> {"ctx", "page", "headed"}
_lock = threading.Lock()

_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

# Marks interactive elements with data-mb-ref so they can be targeted as ref=N.
_FIND_JS = r"""
({query, limit}) => {
  const q = (query || '').toLowerCase();
  const secret = el => el.type === 'password' || /password|one-time-code/i.test(el.autocomplete || '') ||
                       (el.tagName === 'INPUT' && /pass|pwd|otp/i.test((el.name || '') + ' ' + (el.id || '')));
  const sel = 'a,button,input,select,textarea,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[contenteditable=true],summary,label';
  let n = window.__mbRef || 0;
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || st.visibility === 'hidden' || st.display === 'none') continue;
    const text = (el.innerText || (secret(el) ? '' : el.value) || el.getAttribute('aria-label') || el.getAttribute('placeholder') ||
                  el.getAttribute('title') || el.getAttribute('name') || '').trim().replace(/\s+/g, ' ').slice(0, 120);
    const hay = (text + ' ' + (el.getAttribute('href') || '') + ' ' + (el.id || '')).toLowerCase();
    if (q && !hay.includes(q)) continue;
    if (!el.dataset.mbRef) el.dataset.mbRef = String(++n);
    out.push({ref: el.dataset.mbRef, tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || el.getAttribute('role') || null,
              text, href: el.getAttribute('href') || null, name: el.getAttribute('name') || null,
              checked: el.checked ?? null, disabled: el.disabled || null});
    if (out.length >= limit) break;
  }
  window.__mbRef = n;
  return out;
}
"""


# Empties password and code fields, so nothing typed there is left for an AI app to find.
_CLEAR_JS = r"""
() => { for (const el of document.querySelectorAll('input')) {
  if (el.type === 'password' || /password|one-time-code/i.test(el.autocomplete || '') ||
      /pass|pwd|otp/i.test((el.name || '') + ' ' + (el.id || ''))) el.value = '';
} }
"""


def _run(fn, *args, timeout: float = 120, **kwargs):
    """Run fn on the Playwright thread and wait for the result."""
    fut = _exec.submit(fn, *args, **kwargs)
    try:
        return fut.result(timeout=timeout)
    except ToolError:
        raise
    except TimeoutError:
        raise ToolError(f"The browser did not finish within {timeout:.0f}s.")
    except Exception as e:  # Playwright errors carry long call logs; keep the first lines
        msg = str(e).strip().splitlines()
        raise ToolError(" ".join(msg[:3])[:600])


def clean_url(url: str) -> str:
    """A web address whose site name can be trusted: browsers and Python must read the same site in it."""
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        if re.match(r"^[a-z][a-z0-9+.-]*:(?!\d)", url, re.I):  # file:, javascript: and so on
            raise ToolError("Only web pages can be opened.")
        url = "https://" + url
    if len(url) > 8000 or "\\" in url or any(c.isspace() or not c.isprintable() for c in url):
        raise ToolError("That web address isn't valid.")
    host = _host(url)
    if not host or "@" in urlsplit(url).netloc:
        raise ToolError("That web address isn't valid.")
    return url


def _host(url: str) -> str | None:
    """The site as the browser will look it up (accents and look-alike letters show as xn--…), with any port."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode().lower()
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    if not re.fullmatch(r"[a-z0-9._-]+|[0-9a-f:.]+", host):
        return None
    return host + (f":{port}" if port and port not in (80, 443) else "")


def site_for(args: dict[str, Any]) -> str | None:
    """The site a web tool is about to act on: the one it opens, or the page its session has open."""
    if args.get("url"):
        return _host(clean_url(str(args["url"])))
    s = _state["sessions"].get(str(args.get("session") or "default"))
    if not s:
        return None
    return _host(str(_run(lambda: s["page"].url, timeout=10)))


def install_browser() -> None:
    """Download the browser this version needs (about 150 MB). Raises if it didn't work."""
    r = subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], capture_output=True, text=True, timeout=1200)
    if r.returncode != 0:
        raise RuntimeError("The download didn't finish. Check your internet connection and try again.")


def _pw():
    if _state["pw"] is None:
        from playwright.sync_api import sync_playwright

        _state["pw"] = sync_playwright().start()
    return _state["pw"]


def _check_name(name: str) -> str:
    if not _NAME_RE.match(name):
        raise ToolError("Session names may use letters, digits, '-' and '_' only.")
    return name


def _open(name: str, headed: bool = False):
    """Return the session's (context, page), launching Chrome if needed."""
    _check_name(name)
    s = _state["sessions"].get(name)
    if s and s.get("signing_in"):  # checked here too, for a call that was already waiting when the sign-in began
        raise ToolError("The user is signing in, so this window can't be used yet.")
    if s and s["headed"] != headed and headed:
        _close(name)  # relaunch visibly
        s = None
    if s:
        try:
            if s["page"].is_closed():
                s["page"] = s["ctx"].pages[-1] if s["ctx"].pages else s["ctx"].new_page()
            return s["ctx"], s["page"]
        except Exception:
            _state["sessions"].pop(name, None)
    profile = PROFILES / name
    profile.mkdir(parents=True, exist_ok=True)
    kwargs = dict(headless=not headed, viewport=None if headed else {"width": 1280, "height": 900},
                  accept_downloads=True, args=["--disable-blink-features=AutomationControlled"])
    # Playwright's own Chromium: no auto-updater, and it never touches /Applications/Google Chrome.app
    # (launching the real Chrome made its updater try to modify Chrome.app on Deskdoer's behalf).
    try:
        ctx = _pw().chromium.launch_persistent_context(str(profile), **kwargs)
    except Exception as e:
        if "Executable doesn't exist" not in str(e):
            raise
        raise ToolError(f"{NAME}'s browser is not installed. Download it from the Web browser row in the {NAME} panel.")
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(20_000)
    _state["sessions"][name] = {"ctx": ctx, "page": page, "headed": headed}
    return ctx, page


def _keep_out(session: str) -> None:
    """Keep AI apps out of a window the user is signing in to, until the user says they have finished.

    Otherwise an AI app could read the password while it is being typed. This applies in every safety setting.
    """
    from . import activity, server

    s = _state["sessions"].get(session)
    if not s or not s.get("signing_in"):
        return
    with server._ask_lock:
        if not s.get("signing_in"):  # answered while this call was waiting
            return
        if not server.APPROVER:
            raise ToolError("The user is signing in, so this window can't be used yet. Once they say they have finished, "
                            "close the session with web_session_close and open the page again.")
        answer = server.APPROVER(activity.current_client.get(), "carry on in the window where you're signing in",
                                 "Allow this once you have finished signing in. Until then it can't see or use that window.", None)
        if answer == server.DENY:
            raise ToolError("The user is still signing in. Ask them to tell you when they have finished, then try again.")

        def clear():
            for page in s["ctx"].pages:
                for frame in page.frames:
                    try:
                        frame.evaluate(_CLEAR_JS)
                    except Exception:  # a frame that has just gone away has nothing left to clear
                        pass

        _run(clear, timeout=20)
        s["signing_in"] = False


def _close(name: str) -> bool:
    s = _state["sessions"].pop(name, None)
    if not s:
        return False
    try:
        s["ctx"].close()
    except Exception:
        pass
    return True


def _target(page, ref: str | None, selector: str | None, text: str | None):
    if ref:
        return page.locator(f'[data-mb-ref="{ref}"]').first
    if selector:
        return page.locator(selector).first
    if text:
        return page.get_by_text(text, exact=False).first
    raise ToolError("Give one of ref (from web_find), selector, or text.")


def _summary(page) -> dict[str, Any]:
    return {"url": page.url, "title": page.title()}


def register(mcp) -> None:
    def page_tool(fn):
        """A tool that sees or uses the page a session has open."""
        @functools.wraps(fn)
        def kept_out(*args, **kwargs):
            _keep_out(str(kwargs.get("session") or "default"))
            return fn(*args, **kwargs)

        return mcp.tool()(kept_out)

    @page_tool
    def web_navigate(url: str, session: str = "default", wait: str = "load") -> dict[str, Any]:
        """Open a URL in a browser session (hidden Chromium window with its own profile).

        wait: 'load' (default), 'domcontentloaded' or 'networkidle'.
        """
        url = clean_url(url)

        def go():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            resp = page.goto(url, wait_until=wait, timeout=45_000)
            return {**_summary(page), "status": resp.status if resp else None}

        return _run(go, timeout=60)

    @page_tool
    def web_read(session: str = "default", max_chars: int = 30_000, selector: str | None = None) -> dict[str, Any]:
        """Read the current page's visible text (or one element's, by CSS selector)."""
        def read():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            text = page.locator(selector).first.inner_text() if selector else page.inner_text("body")
            text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
            return {**_summary(page), "text": text[:max_chars], "truncated": len(text) > max_chars}

        return _run(read)

    @page_tool
    def web_find(query: str = "", session: str = "default", limit: int = 60) -> list[dict[str, Any]]:
        """List clickable/typeable elements (links, buttons, inputs) matching words, each with a ref.

        Use the ref with web_click / web_type. Empty query lists the first elements on the page.
        """
        def find():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            return page.evaluate(_FIND_JS, {"query": query, "limit": limit})

        return _run(find)

    @page_tool
    def web_click(ref: str | None = None, selector: str | None = None, text: str | None = None, session: str = "default") -> dict[str, Any]:
        """Click an element: by ref (from web_find), CSS/Playwright selector, or visible text."""
        def click():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            _target(page, ref, selector, text).click()
            try:
                page.wait_for_load_state("load", timeout=8_000)
            except Exception:
                pass
            return _summary(page)

        return _run(click)

    @page_tool
    def web_type(
        value: str, ref: str | None = None, selector: str | None = None, session: str = "default",
        submit: bool = False, clear: bool = True,
    ) -> dict[str, Any]:
        """Type into a field (by ref or selector); submit=true presses Enter afterwards. Selects options in <select>."""
        def typ():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            el = _target(page, ref, selector, None)
            tag = el.evaluate("e => e.tagName.toLowerCase()")
            if tag == "select":
                el.select_option(label=value)
            elif clear:
                el.fill(value)
            else:
                el.press_sequentially(value)
            if submit:
                el.press("Enter")
                try:
                    page.wait_for_load_state("load", timeout=10_000)
                except Exception:
                    pass
            return _summary(page)

        return _run(typ)

    @page_tool
    def web_wait_for(text: str | None = None, selector: str | None = None, session: str = "default", timeout_s: int = 20) -> dict[str, Any]:
        """Wait until some text or a selector appears on the page."""
        def wait():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            loc = page.get_by_text(text).first if text else page.locator(selector or "body").first
            loc.wait_for(state="visible", timeout=timeout_s * 1000)
            return {**_summary(page), "found": True}

        return _run(wait, timeout=timeout_s + 10)

    @page_tool
    def web_extract(selector: str, attribute: str | None = None, session: str = "default", limit: int = 200) -> list[Any]:
        """Extract text (or an attribute such as href/src) from every element matching a CSS selector."""
        def ext():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            loc = page.locator(selector)
            n = min(loc.count(), limit)
            if attribute:
                return [loc.nth(i).get_attribute(attribute) for i in range(n)]
            return [loc.nth(i).inner_text().strip() for i in range(n)]

        return _run(ext)

    @page_tool
    def web_eval(script: str, session: str = "default") -> Any:
        """Run JavaScript in the page and return its (JSON-serialisable) result. Example: 'document.title'."""
        def ev():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            return page.evaluate(script)

        return _run(ev)

    @page_tool
    def web_screenshot(session: str = "default", full_page: bool = False, save_to: str | None = None) -> Image:
        """Screenshot the current page; returns the image (also saved to a file)."""
        def shot():
            _, page = _open(session, _state["sessions"].get(session, {}).get("headed", False))
            if save_to:
                path = unique_path(safe_path(save_to, write=True))
            else:
                SHOTS.mkdir(parents=True, exist_ok=True)
                path = SHOTS / f"{session}-{int(time.time())}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(path), full_page=full_page)
            return path

        path = _run(shot)
        return Image(path=str(path))

    @page_tool
    def web_show(session: str = "default") -> dict[str, Any]:
        """Show the session in a visible browser window (keeps the current page)."""
        def show():
            url = None
            s = _state["sessions"].get(session)
            if s:
                url = s["page"].url
            _, page = _open(session, headed=True)
            if url and url != "about:blank":
                page.goto(url)
            page.bring_to_front()
            return {**_summary(page), "visible": True}

        return _run(show, timeout=60)

    @mcp.tool()
    def web_login(url: str, session: str = "default") -> dict[str, Any]:
        """Open a visible window at a sign-in page so the USER can log in themselves.

        Never type a password for the user. The window can't be used until they say they have finished.
        The login is kept in the session's profile for later hidden use.
        """
        url = clean_url(url)

        def login():
            _close(session)  # start clean: nothing an AI app ran on the old page may see what is typed
            _, page = _open(session, headed=True)
            _state["sessions"][session]["signing_in"] = True
            page.goto(url)
            page.bring_to_front()
            return {**_summary(page), "next": "Ask the user to sign in in the browser window, then continue in this session."}

        return _run(login, timeout=60)

    @mcp.tool()
    def web_session_list() -> list[dict[str, Any]]:
        """List browser sessions: saved profiles and which are open."""
        def lst():
            names = sorted({p.name for p in PROFILES.glob("*") if p.is_dir()} | set(_state["sessions"]))
            out = []
            for n in names:
                s = _state["sessions"].get(n)
                out.append({"session": n, "open": bool(s), "visible": bool(s and s["headed"]),
                            "url": s["page"].url if s else None})
            return out

        return _run(lst)

    @mcp.tool()
    def web_session_close(session: str = "default") -> dict[str, Any]:
        """Close a session's browser (its saved logins are kept)."""
        return {"closed": _run(_close, session), "session": session}

    @mcp.tool()
    def web_session_delete(session: str) -> dict[str, Any]:
        """Close a session and move its profile (cookies, logins) to the Bin."""
        _check_name(session)
        _run(_close, session)
        prof = PROFILES / session
        if prof.exists():
            move_to_bin(prof)
        return {"deleted": session}
