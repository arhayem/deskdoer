"""System helpers: date/time, Shortcuts, screenshots, Music."""

from __future__ import annotations

import subprocess
import time
from datetime import datetime
from typing import Any

from .common import NAME, ToolError, run_applescript, safe_path, unique_path


def register_system(mcp) -> None:
    @mcp.tool()
    def get_datetime() -> dict[str, Any]:
        """Current local date, time, weekday and time zone."""
        now = datetime.now().astimezone()
        return {"iso": now.isoformat(timespec="seconds"), "weekday": now.strftime("%A"), "timezone": time.tzname[time.daylight and time.localtime().tm_isdst]}

    @mcp.tool()
    def screenshot_capture(path: str = "~/Desktop/Screenshot.png", window_only: bool = False) -> dict[str, Any]:
        """Take a screenshot of the whole screen (needs Screen Recording permission)."""
        p = unique_path(safe_path(path, write=True))
        cmd = ["screencapture", "-x"] + (["-w"] if window_only else []) + [str(p)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0 or not p.exists():
            raise ToolError(f"Screenshot failed. Allow Screen Recording for {NAME} in System Settings > Privacy & Security.")
        return {"saved_to": str(p)}


def register_shortcuts(mcp) -> None:
    @mcp.tool()
    def shortcuts_list() -> list[str]:
        """List the Shortcuts on this Mac."""
        r = subprocess.run(["shortcuts", "list"], capture_output=True, text=True, timeout=60)
        return [s for s in r.stdout.splitlines() if s.strip()]

    @mcp.tool()
    def shortcuts_run(name: str, input_text: str | None = None) -> dict[str, Any]:
        """Run a Shortcut by name, optionally with text input; returns its text output."""
        cmd = ["shortcuts", "run", name]
        r = subprocess.run(cmd, input=input_text, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise ToolError(f"Shortcut failed: {r.stderr.strip()}")
        return {"output": r.stdout.strip()}


def register_music(mcp) -> None:
    @mcp.tool()
    def music_now_playing() -> dict[str, Any]:
        """What the Music app is playing."""
        out = run_applescript(
            'tell application "Music" to if player state is playing then return (name of current track) & " — " & (artist of current track) else return "not playing"'
        )
        return {"now_playing": out}

    @mcp.tool()
    def music_control(action: str) -> dict[str, Any]:
        """Control Music: play, pause, next or previous."""
        cmds = {"play": "play", "pause": "pause", "next": "next track", "previous": "previous track"}
        if action not in cmds:
            raise ToolError(f"action must be one of {', '.join(cmds)}")
        run_applescript(f'tell application "Music" to {cmds[action]}')
        return {"done": action}
