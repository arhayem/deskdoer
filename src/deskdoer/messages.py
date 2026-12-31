"""Messages (iMessage/SMS): read from the local database, send through the Messages app.

Reading needs Full Disk Access for the app that runs the server, because
~/Library/Messages is protected by macOS.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .common import NAME, ToolError, run_jxa

DB = Path.home() / "Library/Messages/chat.db"
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)


def _conn() -> sqlite3.Connection:
    try:
        c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
        c.execute("select 1 from message limit 1")
        return c
    except sqlite3.Error as e:
        raise ToolError(
            f"Cannot read Messages. Give Full Disk Access to {NAME} "
            f"(System Settings > Privacy & Security > Full Disk Access). Details: {e}"
        )


def _ts(v: int | None) -> str | None:
    if not v:
        return None
    secs = v / 1e9 if v > 1e12 else v
    return (APPLE_EPOCH + timedelta(seconds=secs)).astimezone().isoformat(timespec="minutes")


def _apple_ns(dt: datetime) -> int:
    return int((dt - APPLE_EPOCH).total_seconds() * 1e9)


def _decode_attributed(blob: bytes | None) -> str | None:
    """Pull the plain string out of an NSAttributedString typedstream blob."""
    if not blob:
        return None
    try:
        i = blob.index(b"NSString")
        i = blob.index(b"\x2b", i) + 1  # '+' marks the string
        n = blob[i]
        i += 1
        if n == 0x81:
            n = int.from_bytes(blob[i : i + 2], "little")
            i += 2
        elif n == 0x82:
            n = int.from_bytes(blob[i : i + 4], "little")
            i += 4
        return blob[i : i + n].decode("utf-8", errors="replace")
    except (ValueError, IndexError):
        return None


def _contact_names() -> dict[str, str]:
    """Map phone digits / emails to names using Contacts (best effort)."""
    try:
        from .contacts import _get_store, _cn

        CN = _cn()
        st = _get_store()
        req = CN.CNContactFetchRequest.alloc().initWithKeysToFetch_(
            [CN.CNContactGivenNameKey, CN.CNContactFamilyNameKey, CN.CNContactOrganizationNameKey,
             CN.CNContactPhoneNumbersKey, CN.CNContactEmailAddressesKey]
        )
        out: dict[str, str] = {}

        def visit(c, stop):
            name = " ".join(x for x in (c.givenName(), c.familyName()) if x) or c.organizationName()
            for p in c.phoneNumbers():
                d = "".join(ch for ch in str(p.value().stringValue()) if ch.isdigit())
                if len(d) >= 7:
                    out[d[-9:]] = name
            for e in c.emailAddresses():
                out[str(e.value()).lower()] = name

        st.enumerateContactsWithFetchRequest_error_usingBlock_(req, None, visit)
        return out
    except Exception:
        return {}


def _name_for(handle: str | None, names: dict[str, str]) -> str | None:
    if not handle:
        return None
    if "@" in handle:
        return names.get(handle.lower())
    d = "".join(ch for ch in handle if ch.isdigit())
    return names.get(d[-9:]) if len(d) >= 7 else None


_MSG_SQL = """
select m.ROWID, m.date, m.is_from_me, m.text, m.attributedBody, h.id as handle, c.chat_identifier,
       c.display_name, m.cache_has_attachments
from message m
left join handle h on h.ROWID = m.handle_id
left join chat_message_join cmj on cmj.message_id = m.ROWID
left join chat c on c.ROWID = cmj.chat_id
"""


def _rows_to_dicts(rows, names) -> list[dict[str, Any]]:
    out = []
    for rowid, date, from_me, text, body, handle, chat_id, display, has_att in rows:
        txt = text or _decode_attributed(body)
        out.append(
            {
                "id": rowid,
                "date": _ts(date),
                "from_me": bool(from_me),
                "sender": "me" if from_me else (_name_for(handle, names) or handle),
                "chat": display or _name_for(chat_id, names) or chat_id,
                "chat_id": chat_id,
                "text": txt,
                "has_attachments": bool(has_att),
            }
        )
    return out


def register(mcp) -> None:
    @mcp.tool()
    def list_message_chats(limit: int = 30) -> list[dict[str, Any]]:
        """List recent Messages conversations with the last message of each."""
        c = _conn()
        names = _contact_names()
        rows = c.execute(
            """
            select c.chat_identifier, c.display_name, c.service_name, max(m.date) as last
            from chat c join chat_message_join cmj on cmj.chat_id = c.ROWID
            join message m on m.ROWID = cmj.message_id
            group by c.ROWID order by last desc limit ?""",
            (limit,),
        ).fetchall()
        return [
            {"chat_id": cid, "name": dn or _name_for(cid, names) or cid, "service": svc, "last_message": _ts(last)}
            for cid, dn, svc, last in rows
        ]

    @mcp.tool()
    def read_messages(chat_id: str, limit: int = 50, since_days: int | None = None) -> list[dict[str, Any]]:
        """Read the latest messages in one conversation (chat_id from list_message_chats), oldest first."""
        c = _conn()
        names = _contact_names()
        sql = _MSG_SQL + " where c.chat_identifier = ?"
        args: list[Any] = [chat_id]
        if since_days:
            sql += " and m.date > ?"
            args.append(_apple_ns(datetime.now(timezone.utc) - timedelta(days=since_days)))
        sql += " order by m.date desc limit ?"
        args.append(limit)
        return list(reversed(_rows_to_dicts(c.execute(sql, args).fetchall(), names)))

    @mcp.tool()
    def search_messages(query: str, since_days: int = 365, limit: int = 50) -> list[dict[str, Any]]:
        """Search message text across all conversations (all words must match), newest first."""
        c = _conn()
        names = _contact_names()
        cutoff = _apple_ns(datetime.now(timezone.utc) - timedelta(days=since_days))
        rows = c.execute(_MSG_SQL + " where m.date > ? order by m.date desc", (cutoff,)).fetchall()
        terms = query.lower().split()
        hits = []
        for d in _rows_to_dicts(rows, names):
            hay = f"{d['text'] or ''} {d['sender'] or ''} {d['chat'] or ''}".lower()
            if all(t in hay for t in terms):
                hits.append(d)
                if len(hits) >= limit:
                    break
        return hits

    @mcp.tool()
    def send_message(to: str, text: str) -> dict[str, Any]:
        """Send an iMessage/SMS through the Messages app. 'to' is a phone number, email or chat_id.

        This really sends: only call it when the user has explicitly asked to send this exact text.
        Sending is off unless "Allow sending texts" is ticked in the menu bar app.
        """
        from .services import option

        if not option("allow_send_messages"):
            raise ToolError('Sending texts is switched off. Tick "Allow sending texts" in the Deskdoer menu to enable it.')
        script = r"""
        function main(a) {
          const M = Application('Messages');
          let target;
          try { target = M.chats.byId('any;-;' + a.to); target.id(); }
          catch (e) {
            const svc = M.accounts.whose({serviceType: 'iMessage'})[0];
            target = svc.participants.byName(a.to);
            try { target.name(); } catch (e2) { target = M.buddies.byName(a.to); }
          }
          M.send(a.text, {to: target});
          return {sent: true};
        }"""
        run_jxa(script, {"to": to, "text": text})
        return {"sent_to": to, "text": text}
