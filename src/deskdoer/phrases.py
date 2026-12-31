"""Plain sentences for what an AI app is doing: the question shown before a change, and the list of recent activity.

Names inside a sentence come from the AI app or from other people (a file name, an event title), so they are cut short,
quoted, and can't close their own quotes to rewrite the question.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any, Callable


def clean(v: Any, limit: int = 60) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in str(v)).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def q(v: Any, limit: int = 60) -> str:
    for c in "“”„‟\"«»":
        v = str(v).replace(c, "'")
    return f"“{clean(v, limit)}”"


def _file(a: dict, key: str = "path") -> str:
    return q(PurePosixPath(str(a.get(key) or "")).name or a.get(key) or "a file")


def _people(v: Any) -> str:
    v = [v] if isinstance(v, str) else list(v or [])
    if not v:
        return "no one yet"
    return clean(v[0]) + (f" and {len(v) - 1} more" if len(v) > 1 else "")


def _event(a: dict) -> str:
    from .eventkit import title_of

    t = title_of(0, a.get("event_id"))
    return f"the event {q(t)}" if t else "a calendar event"


def _reminder(a: dict) -> str:
    from .eventkit import title_of

    t = title_of(1, a.get("reminder_id"))
    return f"the reminder {q(t)}" if t else "a reminder"


def _contact(a: dict) -> str:
    from .contacts import name_of

    t = name_of(a.get("contact_id"))
    return f"the contact {q(t)}" if t else "a contact"


ASK: dict[str, Callable[[dict], str]] = {
    "create_draft": lambda a: f"write an email draft to {_people(a.get('to'))}",
    "move_email": lambda a: f"move an email to {q(a.get('to_folder'))}",
    "flag_email": lambda a: "flag an email" if a.get("flagged", True) else "remove the flag from an email",
    "mark_email_read": lambda a: f"mark an email as {'read' if a.get('read', True) else 'unread'}",
    "save_attachment": lambda a: f"save the attachment {q(a['filename'])}" if a.get("filename") else "save an email attachment",
    "create_calendar_event": lambda a: f"add {q(a.get('title'))} to your calendar",
    "update_calendar_event": lambda a: f"change {_event(a)}",
    "delete_calendar_event": lambda a: f"delete {_event(a)}",
    "create_reminder": lambda a: f"add the reminder {q(a.get('title'))}",
    "complete_reminder": lambda a: f"{'tick off' if a.get('completed', True) else 'reopen'} {_reminder(a)}",
    "delete_reminder": lambda a: f"delete {_reminder(a)}",
    "update_contact": lambda a: f"change {_contact(a)}",
    "delete_contact": lambda a: f"permanently delete {_contact(a)}",
    "create_note": lambda a: f"write the note {q(a.get('title'))}",
    "update_note": lambda a: "add to one of your notes" if a.get("append", True) else "replace the text of one of your notes",
    "send_message": lambda a: f"text {clean(a.get('to') or 'someone')}",
    "file_write": lambda a: f"{'replace' if a.get('overwrite') else 'save'} the file {_file(a)}",
    "move_to_trash": lambda a: f"move {_file(a)} to the Bin",
    "word_create": lambda a: f"create the Word document {_file(a)}",
    "excel_create": lambda a: f"create the spreadsheet {_file(a)}",
    "screenshot_capture": lambda a: "take a picture of your screen",
    "shortcuts_run": lambda a: f"run your shortcut {q(a.get('name'))}",
    "music_control": lambda a: f"control Music ({clean(a.get('action'))})",
    "obsidian_write_note": lambda a: f"{'add to' if a.get('append', True) else 'replace'} the Obsidian note {q(a.get('note'))}",
    "todoist_create_task": lambda a: f"add {q(a.get('content'))} to Todoist",
    "todoist_complete_task": lambda a: "tick off a Todoist task",
    "omnifocus_create_task": lambda a: f"add {q(a.get('name'))} to OmniFocus",
    "omnifocus_complete_task": lambda a: "tick off an OmniFocus task",
    "web_session_delete": lambda a: f"delete the browser session {q(a.get('session'))} and its sign-ins",
}
# With the site in front, because that is what decides the answer
ASK_WEB: dict[str, Callable[[dict, str], str]] = {
    "web_navigate": lambda a, site: f"open {site}",
    "web_login": lambda a, site: f"open {site} so you can sign in",
    "web_click": lambda a, site: f"click something on {site}",
    "web_type": lambda a, site: f"type on {site}",
    "web_eval": lambda a, site: f"run its own code on {site}",
    "web_screenshot": lambda a, site: f"save a picture of {site}",
}


def question(tool: str, args: dict, site: str | None = None) -> str:
    """What comes after "<AI app> wants to"."""
    try:
        if tool in ASK_WEB:
            return ASK_WEB[tool](args, clean(site or "a web page", 100))
        return ASK[tool](args)
    except Exception:
        return f"use {tool.replace('_', ' ')}"


DONE = {
    "list_email_accounts": "Looked at mail accounts", "list_email_folders": "Looked at mail folders", "list_emails": "Listed emails",
    "search_emails": "Searched emails", "read_email": "Read an email", "save_attachment": "Saved an attachment",
    "create_draft": "Wrote an email draft", "move_email": "Moved an email", "flag_email": "Flagged an email",
    "mark_email_read": "Marked an email", "list_calendar_names": "Looked at calendars", "list_calendar_events": "Looked at your calendar",
    "create_calendar_event": "Added an event", "update_calendar_event": "Changed an event", "delete_calendar_event": "Deleted an event",
    "file_list": "Looked in a folder", "file_read": "Read a file", "file_search": "Searched files", "file_write": "Saved a file",
    "move_to_trash": "Moved something to the Bin", "finder_reveal": "Showed a file in Finder", "web_navigate": "Opened a web page",
    "web_read": "Read a web page", "web_find": "Looked for buttons on a page", "web_click": "Clicked on a page", "web_type": "Typed on a page",
    "web_eval": "Ran code on a page", "web_screenshot": "Took a picture of a page", "screenshot_capture": "Took a picture of the screen",
    "get_weather": "Checked the weather", "get_datetime": "Checked the time", "send_message": "Sent a text", "read_messages": "Read texts",
    "search_messages": "Searched texts", "read_note": "Read a note", "search_notes": "Searched notes", "list_notes": "Listed notes",
    "create_note": "Wrote a note", "update_note": "Changed a note", "search_contacts": "Searched contacts", "get_contact": "Looked up a contact",
    "update_contact": "Changed a contact", "delete_contact": "Deleted a contact", "list_reminders": "Looked at reminders",
    "create_reminder": "Added a reminder", "complete_reminder": "Ticked off a reminder", "delete_reminder": "Deleted a reminder",
    "shortcuts_run": "Ran a shortcut", "pdf_read": "Read a PDF", "word_read": "Read a Word document", "excel_read": "Read a spreadsheet",
}


WANTED = {
    "move_to_trash": "move a file to the Bin", "file_list": "look in a folder", "file_read": "read a file", "file_search": "search files",
    "file_write": "save a file", "web_navigate": "open a web page", "web_login": "open a sign-in page", "web_click": "click on a page",
    "web_type": "type on a page", "web_eval": "run code on a page", "web_read": "read a web page", "web_screenshot": "take a picture of a page",
    "screenshot_capture": "take a picture of the screen", "shortcuts_run": "run a shortcut", "send_message": "send a text",
    "word_create": "create a Word document", "excel_create": "create a spreadsheet", "pdf_read": "read a PDF",
    "create_draft": "write an email draft",
}
VERBS = ("add", "complete", "create", "delete", "flag", "get", "list", "mark", "move", "read", "save", "search", "update")


def activity_line(tool: str, status: str) -> str:
    """One line for the activity list. Only a call that worked is told as done."""
    words = tool.replace("_", " ")
    if status == "ok":
        return DONE.get(tool, words.capitalize())
    return "Wanted to " + (WANTED.get(tool) or (words if words.split()[0] in VERBS else f"use {words}"))
