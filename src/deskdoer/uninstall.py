"""Remove everything the installer and the app put on this Mac. Used by the menu and by scripts/uninstall.sh.

`python -m deskdoer.uninstall [--everything]`. Files go to the Bin; passwords are deleted from the keychain.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from . import activity, clients
from .common import CONFIG_PATH, HOME, NAME, delete_password, load_config, move_to_bin
from .safelog import LOG

AGENT = HOME / "Library/LaunchAgents/local.deskdoer.plist"
RUNTIME = HOME / "Library/Application Support/deskdoer/runtime"  # where scripts/install.sh puts the program
APPS = (HOME / "Applications/Deskdoer.app", Path("/Applications/Deskdoer.app"))


def targets(everything: bool) -> list[Path]:
    out = [AGENT, *clients.backups()]
    if everything:
        out += [CONFIG_PATH.parent, activity.DB.parent / "activity.db", HOME / "Library/Caches/deskdoer", LOG]
    return [p for p in (*out, *APPS, RUNTIME) if p.exists()]  # the running program goes last


def run(everything: bool) -> list[str]:
    """Do it, and return what happened in plain words."""
    done = []
    for c in clients.CLIENTS:
        if clients.configured(c):
            try:
                done.append(clients.disconnect(c))
            except Exception:
                done.append(f"{c.label} couldn't be disconnected. Remove Deskdoer from its settings by hand.")
    if everything:
        services = {a.get("keychain_service") for a in load_config().get("mail_accounts", [])} | {"deskdoer-todoist"}
        for s in filter(None, services):
            delete_password(s)
        done.append("Saved passwords are deleted.")
    for p in targets(everything):
        try:
            move_to_bin(p)
            done.append(f"{p.name} is in the Bin.")
        except Exception:
            done.append(f"{p.name} couldn't be moved. Remove it by hand.")
    return done


def main() -> None:
    everything = "--everything" in sys.argv
    for app in APPS:
        subprocess.run(["pkill", "-U", str(os.getuid()), "-f", f"^{re.escape(str(app))}/Contents/MacOS/deskdoer"], capture_output=True)
    print("\n".join(run(everything)) or f"{NAME} isn't installed.")
    if not everything:
        print("Settings, saved passwords and the activity list were kept. Add --everything to remove them too.")


if __name__ == "__main__":
    main()
