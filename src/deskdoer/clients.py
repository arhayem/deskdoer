"""AI clients that can use Deskdoer: detect them, and add or remove Deskdoer from their settings."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

HOME = Path.home()
TOOL_PATH = os.pathsep.join(["/opt/homebrew/bin", "/usr/local/bin", str(HOME / ".local/bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])


@dataclass(frozen=True)
class Client:
    key: str
    label: str  # must match activity.display_client() names
    app: str | None  # app bundle that shows it is installed
    config: Path | None  # file holding its MCP settings
    root_key: str = "mcpServers"


CLIENTS = [
    Client("claude_desktop", "Claude Desktop", "/Applications/Claude.app",
           HOME / "Library/Application Support/Claude/claude_desktop_config.json"),
    Client("claude_code", "Claude Code", None, HOME / ".claude.json"),
    Client("cursor", "Cursor", "/Applications/Cursor.app", HOME / ".cursor/mcp.json"),
    Client("vscode", "VS Code", "/Applications/Visual Studio Code.app",
           HOME / "Library/Application Support/Code/User/mcp.json", root_key="servers"),
]


def claude_cli() -> str | None:
    for c in (shutil.which("claude", path=TOOL_PATH), str(HOME / ".local/bin/claude"), "/opt/homebrew/bin/claude"):
        if c and Path(c).exists():
            return c
    return None


def installed(c: Client) -> bool:
    if c.key == "claude_code":
        return claude_cli() is not None
    return bool(c.app and Path(c.app).exists())


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text() or "{}")
    except json.JSONDecodeError:
        raise RuntimeError(f"{path} has comments or is not plain JSON, so it was left alone. Add the connection by hand.")


def configured(c: Client) -> bool:
    try:
        return "deskdoer" in _read(c.config).get(c.root_key, {})
    except RuntimeError:
        return False


def status(c: Client, last_seen: dict[str, float]) -> tuple[str, str]:
    """(state, text): active, connected, ready, not_installed."""
    seen = last_seen.get(c.label)
    if not installed(c):
        return "not_installed", "Not installed"
    if not configured(c):
        return "ready", "Not connected"
    if seen and time.time() - seen < 600:
        return "active", "In use now"
    return "connected", "Connected" + (f", used {_ago(seen)}" if seen else "")


def _ago(ts: float) -> str:
    from .activity import ago

    return ago(ts)


def _backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak-deskdoer")


def _without_us(c: Client, data: dict) -> dict:
    data = copy.deepcopy(data)
    data.get(c.root_key, {}).pop("deskdoer", None)
    return data


def _put(path: Path, data: dict, mode: int) -> None:
    """Replace a settings file in one step, so it is never half written."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".deskdoer-")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _write(c: Client, data: dict) -> None:
    path = c.config.resolve()  # keep a symlinked settings file a symlink
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = 0o600
    if path.exists():
        mode = path.stat().st_mode & 0o777
        _put(_backup_path(path), _without_us(c, _read(path)), 0o600)  # the copy never holds the access key
    _put(path, data, mode)


def clean_backups() -> None:
    """Older versions left the access key in the copies they made of settings files. Take it out."""
    for c in CLIENTS:
        b = _backup_path(c.config.resolve())
        try:
            data = _read(b)
            if "deskdoer" in data.get(c.root_key, {}):
                _put(b, _without_us(c, data), 0o600)
        except (OSError, RuntimeError, AttributeError):
            continue


def backups() -> list[Path]:
    return [b for c in CLIENTS if (b := _backup_path(c.config.resolve())).exists()]


def connect(c: Client, url: str, token: str) -> str:
    if c.key == "claude_code":
        cli = claude_cli()
        if not cli:
            raise RuntimeError("Claude Code is not installed.")
        subprocess.run([cli, "mcp", "remove", "--scope", "user", "deskdoer"], capture_output=True, text=True)
        r = subprocess.run([cli, "mcp", "add", "--scope", "user", "--transport", "http", "deskdoer", url,
                            "--header", f"Authorization: Bearer {token}"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout).replace(token, "•••").strip())
        return "Connected. New sessions can use it now; in an open one, type /mcp."
    data = _read(c.config)
    servers = data.setdefault(c.root_key, {})
    if c.key == "claude_desktop":
        npx = shutil.which("npx", path=TOOL_PATH)
        if not npx:
            raise RuntimeError("Claude Desktop needs Node.js to reach it. Install it from nodejs.org, then connect again.")
        servers["deskdoer"] = {"command": npx,
                                "args": ["-y", "mcp-remote@0.16.6", url, "--header", "Authorization:Bearer ${DESKDOER_TOKEN}"],
                                "env": {"DESKDOER_TOKEN": token}}
        msg = "Connected. Quit and reopen Claude Desktop."
    elif c.key == "vscode":
        servers["deskdoer"] = {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {token}"}}
        msg = "Connected. Use it in Copilot's agent mode."
    else:
        servers["deskdoer"] = {"url": url, "headers": {"Authorization": f"Bearer {token}"}}
        msg = f"Connected. Restart {c.label}."
    _write(c, data)
    return msg


def disconnect(c: Client) -> str:
    if c.key == "claude_code":
        cli = claude_cli()
        if cli:
            subprocess.run([cli, "mcp", "remove", "--scope", "user", "deskdoer"], capture_output=True, text=True)
        return "Claude Code is disconnected."
    data = _read(c.config)
    if data.get(c.root_key, {}).pop("deskdoer", None) is not None:
        _write(c, data)
    return f"{c.label} is disconnected."


def reconnect_configured(url: str, token: str, log: Callable[[str], None] = lambda _: None) -> list[str]:
    """Re-add Deskdoer (new token) to every client that already has it."""
    done = []
    for c in CLIENTS:
        if configured(c):
            try:
                connect(c, url, token)
                done.append(c.label)
            except Exception as e:
                log(f"{c.label}: {e}")
    return done
