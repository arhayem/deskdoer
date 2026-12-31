"""Shared helpers: config, keychain, osascript (JXA) runner, path safety."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError as _SDKToolError

NAME = "Deskdoer"  # what people see; file, folder and package names are separate
HOME = Path.home()
CONFIG_PATH = Path(os.environ.get("DESKDOER_CONFIG", HOME / ".config/deskdoer/config.json"))


class ToolError(_SDKToolError):
    """An error message meant for the model/user (plain language); the SDK passes its text through."""


def load_config() -> dict[str, Any]:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text())
    return {}


# ---------------------------------------------------------------- passwords
# The `security` tool both writes and reads them, so macOS never has to ask whether another program may. It gets the
# password through its input, because a program's arguments can be seen by every other program on the Mac.

SECURITY = "/usr/bin/security"


def _quoted(s: str) -> str:
    if any(not c.isprintable() for c in s):
        raise ToolError("Names and passwords can't contain line breaks or control characters.")
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_password(service: str, account: str, password: str, label: str) -> None:
    if not password or not password.isascii():
        raise ToolError("Use the app-specific password as shown: letters, numbers and dashes.")
    _quoted(password)
    line = (f"add-generic-password -U -s {_quoted(service)} -a {_quoted(account)} -l {_quoted(label)} "
            f"-X {password.encode().hex()}\n")
    subprocess.run([SECURITY, "-i"], input=line, capture_output=True, text=True)
    if keychain_password(service, account) != password:
        raise ToolError("The keychain didn't save the password.")


def keychain_password(service: str, account: str | None = None) -> str:
    """Read a password from the login keychain."""
    r = subprocess.run([SECURITY, "find-generic-password", "-s", service, *(["-a", account] if account else []), "-w"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise ToolError(f"The password for this account isn't in the keychain. Add the account again in the {NAME} panel.")
    return r.stdout.rstrip("\n")


def has_password(service: str) -> bool:
    return subprocess.run([SECURITY, "find-generic-password", "-s", service], capture_output=True).returncode == 0


def delete_password(service: str) -> None:
    for _ in range(20):  # one entry per account
        if subprocess.run([SECURITY, "delete-generic-password", "-s", service], capture_output=True).returncode != 0:
            return


def run_jxa(script: str, args: Any = None, timeout: int = 120) -> Any:
    """Run a JavaScript-for-Automation script.

    The script must define `function main(args) { ... return value; }`.
    `args` is passed as JSON; the return value comes back JSON-decoded.
    """
    wrapper = (
        script
        + "\nfunction run(argv) { const a = JSON.parse(argv[0]); "
        "return JSON.stringify(main(a) ?? null); }"
    )
    try:
        r = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", wrapper, json.dumps(args or {})],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ToolError(f"The app took longer than {timeout}s to answer. Try a narrower request.")
    if r.returncode != 0:
        err = r.stderr.strip()
        if "-1743" in err or "Not authorized" in err:
            raise ToolError(
                "macOS has not allowed automation of this app yet. Open System Settings > "
                f"Privacy & Security > Automation and allow it for {NAME}."
            )
        raise ToolError(f"osascript failed: {err}")
    out = r.stdout.strip()
    return json.loads(out) if out else None


def run_applescript(script: str, timeout: int = 60) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise ToolError(f"osascript failed: {r.stderr.strip()}")
    return r.stdout.strip()


# Where file tools may work, and what stays off limits inside it. An AI client must never be able to reach
# Deskdoer's own settings, token or code, or anything that runs by itself (LaunchAgents, shell start-up files).
LIBRARY = HOME / "Library"
CLOUD_FOLDERS = (LIBRARY / "Mobile Documents/com~apple~CloudDocs", LIBRARY / "CloudStorage")
OWN_CODE = (Path(__file__).resolve().parents[2], HOME / "Applications/Deskdoer.app", Path("/Applications/Deskdoer.app"))


def _inside(path: Path, folder: Path) -> bool:
    """Whether path is folder or below it, however it is spelled (macOS ignores case)."""
    folder = folder.resolve()
    a, b = [p.casefold() for p in path.parts], [p.casefold() for p in folder.parts]
    if a[: len(b)] == b:
        return True
    try:
        f = folder.stat()
    except OSError:
        return False
    for p in (path, *path.parents):
        try:
            st = p.stat()
        except OSError:
            continue
        if (st.st_dev, st.st_ino) == (f.st_dev, f.st_ino):
            return True
    return False


def _refusal(path: Path, root: Path, write: bool) -> str | None:
    """Why a path inside an allowed folder is still off limits, or None."""
    parts = [p.casefold() for p in path.relative_to(root).parts]
    if any(p.startswith(".") for p in parts):
        return "is hidden, and hidden files often hold passwords and settings"
    if _inside(path, CONFIG_PATH.parent):
        return f"belongs to {NAME} itself"
    if _inside(path, LIBRARY) and not any(_inside(path, c) for c in CLOUD_FOLDERS):
        return "is in your Library, where apps keep their private data"
    if any(a == "users" and c == "library" for a, c in zip(parts, parts[2:])):
        return "is in a Library folder, where apps keep their private data"
    if write:
        if any(_inside(path, d) or _inside(d.resolve(), path) for d in OWN_CODE):
            return f"holds {NAME} itself"
        if any(p.endswith(".app") for p in parts[:-1]):
            return "is inside an app"
        if path == root or path.parent == Path("/Volumes"):
            return "is a whole drive or home folder"
    return None


def safe_path(p: str, must_exist: bool = False, write: bool = False) -> Path:
    """Expand ~ and refuse paths outside the home folder, other drives and /tmp, or off limits inside them.

    write=True for anything that creates, changes or moves the path. Give it the final file, not just its folder.
    """
    path = Path(os.path.expanduser(p)).resolve()
    roots = [HOME.resolve(), Path("/Volumes"), Path("/private/tmp")]
    root = next((r for r in roots if path == r or r in path.parents), None)
    if root is None:
        raise ToolError(f"{path} is outside your home folder; refused.")
    why = _refusal(path, root, write)
    if why:
        raise ToolError(f"{path} {why}; {NAME} doesn't let AI apps use it.")
    if must_exist and not path.exists():
        raise ToolError(f"{path} does not exist.")
    return path


def unique_path(path: Path) -> Path:
    """Return path, or path with ' (n)' appended if it already exists."""
    if not path.exists():
        return path
    stem, suffix, n = path.stem, path.suffix, 2
    while True:
        cand = path.with_name(f"{stem} ({n}){suffix}")
        if not cand.exists():
            return cand
        n += 1


def move_to_bin(path: Path) -> str:
    """Move a file or folder to the Bin with NSFileManager (no Finder automation prompt)."""
    from Foundation import NSURL, NSFileManager

    ok, new_url, err = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        NSURL.fileURLWithPath_(str(path)), None, None
    )
    if not ok:
        raise ToolError(f"Could not move {path} to the Bin: {err}")
    return str(new_url.path()) if new_url else ""

