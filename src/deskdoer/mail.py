"""Mail over IMAP (works with iCloud, Gmail, Fastmail, ... using app passwords).

IMAP rather than Mail.app scripting: it is fast, needs no Automation
permission, and drafts appended to the server's Drafts folder appear in
Apple Mail on every device.

Email ids look like  "<account>:<folder>:<uid>".
"""

from __future__ import annotations

import email
import email.utils
import imaplib
import mimetypes
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from email.policy import default as default_policy
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator

from .common import NAME, ToolError, keychain_password, load_config, safe_path, unique_path

HEADER_FIELDS = "FROM TO CC SUBJECT DATE MESSAGE-ID"
SKIP_FOLDERS_FOR_SEARCH = {"junk", "spam", "deleted messages", "trash", "drafts", "bin"}


# ---------------------------------------------------------------- accounts

def _accounts() -> list[dict[str, Any]]:
    accts = load_config().get("mail_accounts", [])
    if not accts:
        raise ToolError(f"No mail account yet. Add one in the {NAME} panel.")
    return accts


def _account(name: str | None) -> dict[str, Any]:
    accts = _accounts()
    if not name:
        return accts[0]
    for a in accts:
        if a["name"].lower() == name.lower():
            return a
    raise ToolError(f"Unknown account '{name}'. Known: {', '.join(a['name'] for a in accts)}")


@contextmanager
def _connect(acct: dict[str, Any]) -> Iterator[imaplib.IMAP4_SSL]:
    if acct.get("security") == "starttls":
        # Proton Mail Bridge and similar local bridges: plain IMAP upgraded with STARTTLS.
        # The bridge's certificate is self-signed, so it is trusted only for a local address.
        import ssl

        ctx = ssl.create_default_context()
        if acct["host"] in ("127.0.0.1", "localhost"):
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        conn = imaplib.IMAP4(acct["host"], int(acct.get("port", 1143)), timeout=60)
        conn.starttls(ssl_context=ctx)
    else:
        conn = imaplib.IMAP4_SSL(acct["host"], int(acct.get("port", 993)), timeout=60)
    try:
        conn.login(acct["login"], keychain_password(acct["keychain_service"], acct["login"]))
        yield conn
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def _q(folder: str) -> str:
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _select(conn: imaplib.IMAP4_SSL, folder: str, readonly: bool = True) -> None:
    typ, data = conn.select(_q(folder), readonly=readonly)
    if typ != "OK":
        raise ToolError(f"Cannot open folder '{folder}': {data}")


def _make_id(acct: dict[str, Any], folder: str, uid: str | bytes) -> str:
    if isinstance(uid, bytes):
        uid = uid.decode()
    return f"{acct['name']}:{folder}:{uid}"


def _parse_id(email_id: str) -> tuple[dict[str, Any], str, str]:
    try:
        name, rest = email_id.split(":", 1)
        folder, uid = rest.rsplit(":", 1)
    except ValueError:
        raise ToolError(f"Bad email id '{email_id}'. Expected '<account>:<folder>:<uid>'.")
    return _account(name), folder, uid


# ---------------------------------------------------------------- parsing

_LIST_RE = re.compile(rb'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)$')


def _folders(conn: imaplib.IMAP4_SSL) -> list[dict[str, Any]]:
    typ, data = conn.list()
    out = []
    for line in data or []:
        if isinstance(line, tuple):  # literal folder name
            meta, name = line
            m = _LIST_RE.match(meta.rstrip() + b" X")
            flags = m.group("flags").decode() if m else ""
            out.append({"name": name.decode(), "flags": flags})
            continue
        m = _LIST_RE.match(line)
        if not m:
            continue
        name = m.group("name").strip()
        if name.startswith(b'"'):
            name = name[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
        out.append({"name": _decode_utf7(name.decode()), "flags": m.group("flags").decode()})
    return out


def _decode_utf7(s: str) -> str:
    """Decode IMAP modified UTF-7 folder names."""
    def repl(m: re.Match) -> str:
        part = m.group(1)
        if part == "":
            return "&"
        import base64
        b = part.replace(",", "/")
        b += "=" * (-len(b) % 4)
        return base64.b64decode(b).decode("utf-16-be")
    return re.sub(r"&([^-]*)-", repl, s)


def _special_folder(conn: imaplib.IMAP4_SSL, flag: str, fallbacks: list[str]) -> str:
    folders = _folders(conn)
    for f in folders:
        if flag.lower() in f["flags"].lower():
            return f["name"]
    names = {f["name"].lower(): f["name"] for f in folders}
    for fb in fallbacks:
        if fb.lower() in names:
            return names[fb.lower()]
    raise ToolError(f"Could not find a {flag} folder.")


def _hdr(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:
        return value.strip()


def _fetch_headers(conn: imaplib.IMAP4_SSL, uids: list[bytes]) -> list[dict[str, Any]]:
    """Fetch summary headers + flags for UIDs (selected folder)."""
    results: list[dict[str, Any]] = []
    for i in range(0, len(uids), 200):
        chunk = b",".join(uids[i : i + 200])
        typ, data = conn.uid("FETCH", chunk, f"(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})])")
        if typ != "OK":
            continue
        pending_meta = b""
        for item in data:
            if isinstance(item, tuple):
                meta, raw = item
                pending = {"meta": meta, "raw": raw}
                results.append(pending)
            elif isinstance(item, bytes) and results and "done" not in results[-1]:
                results[-1]["meta"] += item  # trailing items such as FLAGS after the literal
                results[-1]["done"] = True
        del pending_meta
    out = []
    for r in results:
        meta = r["meta"].decode(errors="replace")
        uid = re.search(r"UID (\d+)", meta)
        flags = re.search(r"FLAGS \(([^)]*)\)", meta)
        size = re.search(r"RFC822\.SIZE (\d+)", meta)
        msg = email.message_from_bytes(r["raw"])
        flag_s = flags.group(1) if flags else ""
        out.append(
            {
                "uid": uid.group(1) if uid else "",
                "from": _hdr(msg.get("From")),
                "to": _hdr(msg.get("To")),
                "cc": _hdr(msg.get("Cc")),
                "subject": _hdr(msg.get("Subject")),
                "date": _iso_date(msg.get("Date")),
                "message_id": (msg.get("Message-ID") or "").strip(),
                "read": "\\Seen" in flag_s,
                "flagged": "\\Flagged" in flag_s,
                "size": int(size.group(1)) if size else None,
            }
        )
    return out


def _iso_date(value: str | None) -> str:
    if not value:
        return ""
    try:
        return email.utils.parsedate_to_datetime(value).isoformat()
    except Exception:
        return value


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html_to_text(html: str) -> str:
    s = _Stripper()
    s.feed(html)
    text = "".join(s.parts)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


def _body_text(msg: Message) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))  # type: ignore[attr-defined]
    if part is None:
        return ""
    content = part.get_content()
    if part.get_content_subtype() == "html":
        return _html_to_text(content)
    return content


def _attachments(msg: Message) -> list[Message]:
    return list(msg.iter_attachments())  # type: ignore[attr-defined]


def _fetch_full(acct: dict[str, Any], folder: str, uid: str) -> EmailMessage:
    with _connect(acct) as conn:
        _select(conn, folder)
        typ, data = conn.uid("FETCH", uid, "(BODY.PEEK[])")
        raw = next((d[1] for d in data or [] if isinstance(d, tuple)), None)
        if typ != "OK" or raw is None:
            raise ToolError(f"Email uid {uid} not found in '{folder}'.")
    return email.message_from_bytes(raw, policy=default_policy)  # type: ignore[return-value]


# ---------------------------------------------------------------- tools

def register(mcp) -> None:
    @mcp.tool()
    def list_email_accounts() -> list[dict[str, Any]]:
        """List the configured mail accounts (name, address, server)."""
        return [{"name": a["name"], "address": a.get("address", a["login"]), "host": a["host"]} for a in _accounts()]

    @mcp.tool()
    def list_email_folders(account: str | None = None) -> list[dict[str, Any]]:
        """List the folders (mailboxes) of a mail account. Defaults to the first account."""
        acct = _account(account)
        with _connect(acct) as conn:
            return _folders(conn)

    @mcp.tool()
    def list_emails(
        folder: str = "INBOX", account: str | None = None, limit: int = 20, unread_only: bool = False
    ) -> list[dict[str, Any]]:
        """List the most recent emails in a folder, newest first."""
        acct = _account(account)
        with _connect(acct) as conn:
            _select(conn, folder)
            typ, data = conn.uid("SEARCH", None, "UNSEEN" if unread_only else "ALL")
            uids = (data[0] or b"").split()[-max(1, min(limit, 200)) :]
            rows = _fetch_headers(conn, uids)
        rows.sort(key=lambda r: int(r["uid"] or 0), reverse=True)
        for r in rows:
            r["id"] = _make_id(acct, folder, r.pop("uid"))
        return rows

    @mcp.tool()
    def search_emails(
        query: str,
        account: str | None = None,
        folder: str | None = None,
        since_days: int = 180,
        search_body: bool = False,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Search emails by words in sender, recipients or subject (all words must match).

        folder: one folder, or omit to search every folder except Junk, Trash and Drafts.
        since_days: how far back to look (default 180).
        search_body: also match the message body (slower; server-side TEXT search).
        """
        acct = _account(account)
        terms = [t.lower() for t in query.split() if t.strip()]
        since = (datetime.now() - timedelta(days=since_days)).strftime("%d-%b-%Y")
        found: list[dict[str, Any]] = []
        with _connect(acct) as conn:
            if folder:
                folders = [folder]
            else:
                folders = [
                    f["name"]
                    for f in _folders(conn)
                    if "\\Noselect" not in f["flags"]
                    and f["name"].lower() not in SKIP_FOLDERS_FOR_SEARCH
                    and not any(x in f["flags"] for x in ("\\Junk", "\\Trash", "\\Drafts"))
                ]
            for fld in folders:
                try:
                    _select(conn, fld)
                except ToolError:
                    continue
                typ, data = conn.uid("SEARCH", None, "SINCE", since)
                uids = (data[0] or b"").split() if typ == "OK" else []
                body_hits: set[bytes] = set()
                if search_body and query.strip():
                    try:
                        typ, d2 = conn.uid("SEARCH", "CHARSET", "UTF-8", "SINCE", since, "TEXT", _q(query))
                        if typ == "OK":
                            body_hits = set((d2[0] or b"").split())
                    except imaplib.IMAP4.error:
                        pass
                if not uids:
                    continue
                for row in _fetch_headers(conn, uids):
                    hay = " ".join([row["from"], row["to"], row["cc"], row["subject"]]).lower()
                    if all(t in hay for t in terms) or row["uid"].encode() in body_hits:
                        row["id"] = _make_id(acct, fld, row.pop("uid"))
                        row["folder"] = fld
                        found.append(row)
        found.sort(key=lambda r: r["date"], reverse=True)
        return found[: max(1, min(limit, 200))]

    @mcp.tool()
    def read_email(email_id: str, max_chars: int = 20000) -> dict[str, Any]:
        """Read one email: headers, plain-text body and a list of attachments."""
        acct, folder, uid = _parse_id(email_id)
        msg = _fetch_full(acct, folder, uid)
        body = _body_text(msg)
        atts = [
            {
                "index": i,
                "filename": a.get_filename() or f"attachment-{i}",
                "content_type": a.get_content_type(),
                "size": len(a.get_payload(decode=True) or b""),
            }
            for i, a in enumerate(_attachments(msg))
        ]
        return {
            "id": email_id,
            "from": _hdr(msg.get("From")),
            "to": _hdr(msg.get("To")),
            "cc": _hdr(msg.get("Cc")),
            "reply_to": _hdr(msg.get("Reply-To")),
            "subject": _hdr(msg.get("Subject")),
            "date": _iso_date(msg.get("Date")),
            "message_id": (msg.get("Message-ID") or "").strip(),
            "in_reply_to": (msg.get("In-Reply-To") or "").strip(),
            "body": body[:max_chars] + ("\n[... truncated]" if len(body) > max_chars else ""),
            "attachments": atts,
        }

    @mcp.tool()
    def save_attachment(
        email_id: str, index: int | None = None, filename: str | None = None, dest_dir: str = "~/Downloads"
    ) -> dict[str, Any]:
        """Save an email attachment to disk (by index from read_email, or by filename). Never overwrites."""
        acct, folder, uid = _parse_id(email_id)
        atts = _attachments(_fetch_full(acct, folder, uid))
        chosen = None
        for i, a in enumerate(atts):
            if (index is not None and i == index) or (filename and a.get_filename() == filename):
                chosen = a
                break
        if chosen is None:
            raise ToolError(f"No such attachment. The email has {len(atts)} attachment(s).")
        # The sender picks the name, so it can't be hidden (.zshrc), and the final path is what gets checked
        name = Path(chosen.get_filename() or "").name.lstrip(". ") or "attachment"
        out = safe_path(str(safe_path(dest_dir) / name), write=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        out = unique_path(out)
        out.write_bytes(chosen.get_payload(decode=True) or b"")
        return {"saved_to": str(out), "bytes": out.stat().st_size}

    @mcp.tool()
    def create_draft(
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        attachments: list[str] | None = None,
        reply_to_email_id: str | None = None,
        account: str | None = None,
    ) -> dict[str, Any]:
        """Create a draft in the account's Drafts folder (it appears in Apple Mail). Never sends.

        attachments: file paths. reply_to_email_id: makes the draft a threaded reply to that email.
        """
        acct = _account(account)
        msg = EmailMessage()
        msg["From"] = acct.get("from") or acct.get("address") or acct["login"]
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        if bcc:
            msg["Bcc"] = ", ".join(bcc)
        if reply_to_email_id:
            r_acct, r_folder, r_uid = _parse_id(reply_to_email_id)
            orig = _fetch_full(r_acct, r_folder, r_uid)
            mid = (orig.get("Message-ID") or "").strip()
            if mid:
                msg["In-Reply-To"] = mid
                refs = (orig.get("References") or "").split()
                msg["References"] = " ".join(refs + [mid])
        msg["Subject"] = subject
        msg["Date"] = email.utils.formatdate(localtime=True)
        domain = (msg["From"].split("@")[-1].strip("> ") or "localhost")
        msg["Message-ID"] = email.utils.make_msgid(domain=domain)
        msg.set_content(body)
        for p in attachments or []:
            path = safe_path(p, must_exist=True)
            ctype, _ = mimetypes.guess_type(path.name)
            maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
            msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
        with _connect(acct) as conn:
            drafts = _special_folder(conn, "\\Drafts", ["Drafts", "[Gmail]/Drafts"])
            typ, data = conn.append(_q(drafts), "(\\Draft \\Seen)", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            if typ != "OK":
                raise ToolError(f"Saving the draft failed: {data}")
            m = re.search(rb"APPENDUID \d+ (\d+)", data[0] or b"")
        return {
            "status": "draft saved (not sent)",
            "folder": drafts,
            "id": _make_id(acct, drafts, m.group(1)) if m else None,
            "message_id": msg["Message-ID"],
        }

    @mcp.tool()
    def move_email(email_id: str, to_folder: str) -> dict[str, Any]:
        """Move an email to another folder of the same account (e.g. 'Archive', 'Deleted Messages')."""
        acct, folder, uid = _parse_id(email_id)
        with _connect(acct) as conn:
            _select(conn, folder, readonly=False)
            typ, data = conn.uid("MOVE", uid, _q(to_folder))
            if typ != "OK":
                typ, data = conn.uid("COPY", uid, _q(to_folder))
                if typ != "OK":
                    raise ToolError(f"Move failed: {data}")
                conn.uid("STORE", uid, "+FLAGS.SILENT", "(\\Deleted)")
                conn.expunge()
        return {"moved": email_id, "to": to_folder}

    def _store(email_id: str, flag: str, on: bool) -> dict[str, Any]:
        acct, folder, uid = _parse_id(email_id)
        with _connect(acct) as conn:
            _select(conn, folder, readonly=False)
            typ, data = conn.uid("STORE", uid, "+FLAGS.SILENT" if on else "-FLAGS.SILENT", f"({flag})")
            if typ != "OK":
                raise ToolError(f"Update failed: {data}")
        return {"id": email_id, flag: on}

    @mcp.tool()
    def flag_email(email_id: str, flagged: bool = True) -> dict[str, Any]:
        """Flag or unflag an email."""
        return _store(email_id, "\\Flagged", flagged)

    @mcp.tool()
    def mark_email_read(email_id: str, read: bool = True) -> dict[str, Any]:
        """Mark an email read or unread."""
        return _store(email_id, "\\Seen", read)
