"""A made-up home folder for the tests. Import this before anything from deskdoer."""

import json
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="deskdoer-test-")).resolve()
HOME = TMP / "home"
os.environ["HOME"] = str(HOME)
os.environ["DESKDOER_CONFIG"] = str(HOME / ".config/deskdoer/config.json")
os.environ.pop("PLAYWRIGHT_BROWSERS_PATH", None)
for d in ("Documents/Work", "Desktop", "Downloads", ".ssh", ".config/deskdoer", "Library/LaunchAgents", "Library/Logs",
          "Library/Mobile Documents/com~apple~CloudDocs", "Applications/Deskdoer.app/Contents", "Applications/Other.app/Contents"):
    (HOME / d).mkdir(parents=True)
(HOME / ".ssh/id").write_text("secret")
(HOME / "Documents/note.txt").write_text("hello")
(HOME / "Documents/link").symlink_to(HOME / ".ssh")

# Never reach the real keychain: a stand-in that writes down what it was given.
SECURITY = TMP / "security"
SECURITY.write_text(f"""#!{sys.executable}
import json, re, sys
from pathlib import Path
here = Path({str(TMP)!r})
calls, store = here / "security-calls", here / "security-store"
items = json.loads(store.read_text()) if store.exists() else {{}}
with calls.open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "-i":
    line = sys.stdin.read()
    items[re.search(r'-s "([^"]*)"', line)[1]] = bytes.fromhex(re.search(r"-X ([0-9a-f]+)", line)[1]).decode()
    store.write_text(json.dumps(items))
elif sys.argv[1] == "find-generic-password":
    got = items.get(sys.argv[sys.argv.index("-s") + 1])
    print(got) if got else sys.exit(44)
elif sys.argv[1] == "delete-generic-password":
    items.pop(sys.argv[sys.argv.index("-s") + 1], None)
    store.write_text(json.dumps(items))
""")
SECURITY.chmod(0o755)

from deskdoer import common, server  # noqa: E402

common.SECURITY = str(SECURITY)
CONFIG = common.CONFIG_PATH


def config(**kw):
    CONFIG.write_text(json.dumps(kw))


class Tools:
    """Collects a module's tools, wrapped in the real policy."""

    def __init__(self):
        self.fn = {}
        self.service_of = {}

    def tool(self, *a, **kw):
        def deco(f):
            self.fn[f.__name__] = f
            return f
        return deco


def tools(register, key, label):
    t = Tools()
    register(server._ServiceProxy(t, key, label))
    return t.fn
