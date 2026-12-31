"""Add a mail account from the command line. The panel does the same: Mail → Add an account.

The password goes to the login keychain and is never shown or put on a command line. From this folder:

  uv run python scripts/add-mail-account.py --name iCloud --host imap.mail.me.com --login NAME --address you@icloud.com
      (prompts for the app-specific password)
  uv run python scripts/add-mail-account.py --name Proton --host 127.0.0.1 --port 1143 --starttls --login you@proton.me --address you@proton.me
      (Proton Mail Bridge; use the password Bridge shows, not your Proton password)
  uv run python scripts/add-mail-account.py --name iCloud --from-env "/path/.env" --host imap.mail.me.com
      (reads ICLOUD_MAIL_USER / ICLOUD_MAIL_APP_PASSWORD from a .env file; nothing is printed)
"""
import argparse
import getpass
import re
import sys
from pathlib import Path

from deskdoer.common import NAME, load_config, save_password
from deskdoer.services import save_config

ap = argparse.ArgumentParser()
ap.add_argument("--name", required=True)
ap.add_argument("--host", required=True)
ap.add_argument("--port", type=int, default=993)
ap.add_argument("--login")
ap.add_argument("--address")
ap.add_argument("--from-env")
ap.add_argument("--starttls", action="store_true", help="for Proton Mail Bridge: --host 127.0.0.1 --port 1143 --starttls")
a = ap.parse_args()

password = None
if a.from_env:
    env = dict(re.findall(r'^([A-Z0-9_]+)=(.*)$', Path(a.from_env).read_text(), re.M))
    env = {k: v.strip().strip('"').strip("'") for k, v in env.items()}
    user = env["ICLOUD_MAIL_USER"]
    password = env["ICLOUD_MAIL_APP_PASSWORD"]
    a.address = a.address or user
    a.login = a.login or (user.split("@")[0] if a.host.endswith("me.com") else user)
if not a.login:
    sys.exit("--login is required")
password = password or getpass.getpass(f"App-specific password for {a.login}: ")

service = f"deskdoer-mail-{a.name.lower()}"
save_password(service, a.login, password, f"{NAME} mail ({a.name})")
cfg = load_config()
cfg["mail_accounts"] = [x for x in cfg.get("mail_accounts", []) if x["name"].lower() != a.name.lower()] + [{
    "name": a.name, "host": a.host, "port": a.port, "login": a.login, "address": a.address or a.login, "keychain_service": service,
    **({"security": "starttls"} if a.starttls else {})}]
save_config(cfg)
print(f"{a.name} is added. Its password is in your login keychain.")
