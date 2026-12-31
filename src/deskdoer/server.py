"""Deskdoer MCP server.

Normally it runs inside the Deskdoer menu bar app over local HTTP, so the app
holds the macOS permissions (Calendars, Contacts, ...). `deskdoer-server`
runs the same tools over stdio as a fallback.

Every service's tools are registered, but the tool list only shows services
that are usable (switched on, installed, beta allowed), and each call goes
through the policy below, so changes take effect without a restart.

Policy, in order: paused -> app off -> read only -> ask the user (changes, and opening web pages).
"""

from __future__ import annotations

import functools
import importlib
import json
import threading
import time
from typing import Callable

from mcp.server.mcpserver import MCPServer

from . import activity
from .common import NAME, ToolError, load_config
from .phrases import question
from .safelog import log
from .safelog import start as start_log
from .services import ALWAYS_ASK, OUTGOING, SERVICES, changes, option, usable

# Set by the menu bar app: approver(ai_app, sentence, details, what_a_grant_covers or None) -> DENY, ONCE or GRANT.
# Called off the main thread.
APPROVER: Callable[[str, str, str, str | None], int] | None = None
DENY, ONCE, GRANT = 0, 1, 2
GRANT_MINUTES = 15
_grants: dict[tuple[str, str], float] = {}  # (AI app, what it covers) -> when the permission ends
_ask_lock = threading.Lock()


def clear_grants() -> None:
    """Forget every "allow for a while" (called when a safety setting changes)."""
    _grants.clear()


def _scope(tool: str, key: str, label: str, site: str | None) -> tuple[str, str] | None:
    """What a 15-minute permission would cover, and its name. None when it has to be asked every time.

    Web permissions are for one site only: anything an AI app opens or types can carry your information to that site.
    Running code on a page can send it to any site, so that is a separate permission.
    """
    if tool in ALWAYS_ASK:
        return None
    if key != "web":
        return key, f"changes in {label}"
    if not site:
        return None
    return (f"code:{site}", f"code on {site}") if tool == "web_eval" else (f"site:{site}", site)


def _approved(client: str, tool: str, key: str, label: str, args: dict) -> bool:
    """Ask the user, unless they allowed this a moment ago. No one to ask means no."""
    with _ask_lock:  # one question at a time, so calls that were waiting benefit from the answer
        site = None
        if key == "web" and tool != "web_session_delete":
            from .webauto import site_for

            site = site_for(args)
        scope = _scope(tool, key, label, site)
        if scope and _grants.get((client, scope[0]), 0) > time.monotonic():
            return True
        if not APPROVER:
            return False
        answer = APPROVER(client, question(tool, args, site), _preview(args), scope[1] if scope else None)
        if answer == GRANT and scope:
            _grants[(client, scope[0])] = time.monotonic() + GRANT_MINUTES * 60
        return answer in (ONCE, GRANT)


class DeskdoerServer(MCPServer):
    """MCPServer that hides the tools of services that are not usable."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.service_of: dict[str, str] = {}

    async def list_tools(self):
        cfg = load_config()
        if option("paused", cfg=cfg):
            return []
        tools = await super().list_tools()
        return [t for t in tools if usable(self.service_of.get(t.name, "system"), cfg)]


def _client_name(ctx) -> str | None:
    """The client's name: from initialize (handshake protocol), the request's _meta (2026-07-28+), or the session."""
    params = ctx.params if isinstance(ctx.params, dict) else {}
    if ctx.method == "initialize":
        return (params.get("clientInfo") or {}).get("name")
    for key, value in (params.get("_meta") or {}).items():
        if key.endswith("clientInfo") and isinstance(value, dict):
            return value.get("name")
    cp = getattr(ctx.session, "client_params", None)
    info = getattr(cp, "client_info", None) or getattr(cp, "clientInfo", None)
    return getattr(info, "name", None)


async def _client_middleware(ctx, call_next):
    """Remember which AI client is talking, for the activity log and the AI clients list."""
    try:
        name = _client_name(ctx)
    except Exception:
        name = None
    client = activity.display_client(name)
    activity.current_client.set(client)
    if ctx.method in ("initialize", "tools/list", "tools/call"):
        try:
            activity.seen_client(client)
        except Exception:
            log.exception("could not note which AI app is connected")
    return await call_next(ctx)


def _preview(args: dict, each: int = 300) -> str:
    """What is being asked, one line per value. Long values are cut one by one, so none can push another out of sight."""
    lines = []
    for k, v in args.items():
        if v is None:
            continue
        text = json.dumps(v, ensure_ascii=True, default=str) if not isinstance(v, str) else json.dumps(v, ensure_ascii=False)[1:-1]
        text = "".join(c if c.isprintable() else "?" for c in text)
        name = k.replace("_", " ").capitalize()
        lines.append(f"{name}: {text}" if len(text) <= each else f"{name}: {text[:each]} … ({len(text)} characters)")
    return "\n".join(sorted(lines, key=len))


def _policy(tool: str, key: str, label: str, args: dict) -> None:
    """Raise ToolError (and log the block) if this call is not allowed now."""
    cfg = load_config()
    client = activity.current_client.get()
    changing = changes(tool, args)
    reason = kind = None
    if option("paused", cfg=cfg):
        kind, reason = "Paused", f"{NAME} is paused. The user can resume it from the menu bar."
    elif not usable(key, cfg):
        kind, reason = "Off", f"{label} is switched off in {NAME}."
    elif changing and option("read_only", cfg=cfg):
        kind, reason = "ReadOnly", f"{NAME} is set to Read only, so nothing can be changed."
    if reason:
        activity.record_call(tool, key, client, "blocked", 0, kind)
        raise ToolError(reason)
    ask = option("strict", cfg=cfg) and changing or tool in OUTGOING and (option("strict", cfg=cfg) or option("read_only", cfg=cfg))
    if ask and not _approved(client, tool, key, label, args):
        activity.record_call(tool, key, client, "denied", 0, "Declined")
        raise ToolError(f"The user didn't allow this in {NAME}. Don't try it another way; ask them first.")


class _ServiceProxy:
    """Looks like the server to a module's register(); wraps every tool with the policy and the activity log."""

    def __init__(self, mcp: DeskdoerServer, key: str, label: str):
        self._mcp, self._key, self._label = mcp, key, label

    def tool(self, *args, **kwargs):
        real = self._mcp.tool(*args, **kwargs)
        key, label = self._key, self._label

        def deco(fn):
            name = kwargs.get("name") or fn.__name__

            @functools.wraps(fn)
            def guarded(*a, **kw):
                _policy(name, key, label, kw)
                client = activity.current_client.get()
                t0 = time.monotonic()
                try:
                    result = fn(*a, **kw)
                except ToolError as e:
                    activity.record_call(name, key, client, "error", int((time.monotonic() - t0) * 1000), type(e).__name__)
                    raise
                except Exception as e:
                    log.exception(f"{name} failed")
                    activity.record_call(name, key, client, "error", int((time.monotonic() - t0) * 1000), type(e).__name__)
                    raise ToolError(f"{type(e).__name__}: {e}") from e
                activity.record_call(name, key, client, "ok", int((time.monotonic() - t0) * 1000))
                return result

            real(guarded)
            self._mcp.service_of[name] = key
            return fn

        return deco


def build() -> DeskdoerServer:
    mcp = DeskdoerServer(
        "deskdoer",
        instructions=(
            "Access to this Mac's apps (Mail, Calendar, Contacts, Reminders, Notes, Messages, Finder, Office documents, "
            "web automation, Shortcuts, weather and more), limited to what the user has switched on in Deskdoer. "
            "Mail tools create drafts only; they never send. Email ids look like '<account>:<folder>:<uid>'. "
            "Dates are ISO 8601 in local time. If a call is blocked by the user's settings, tell the user rather than retrying."
        ),
        middleware=[_client_middleware],
    )
    for s in SERVICES:
        mod_name, fn_name = s.register.split(":")
        try:
            getattr(importlib.import_module(mod_name), fn_name)(_ServiceProxy(mcp, s.key, s.label))
        except Exception:
            log.exception(f"could not load {s.key}")
    return mcp


def main() -> None:
    start_log()
    activity.scrub()
    log.info("starting without the menu bar app")
    build().run("stdio")


if __name__ == "__main__":
    main()
