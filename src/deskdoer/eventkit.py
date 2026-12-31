"""Calendar and Reminders through Apple's EventKit (handles repeating events properly)."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any

from .common import NAME, ToolError

EVENT, REMINDER = 0, 1
_store = None
_lock = threading.Lock()


def _ek():
    import EventKit  # imported lazily so the server starts even without PyObjC

    return EventKit


def store(kind: int):
    """Return an authorised EKEventStore, asking macOS for access if needed."""
    global _store
    EK = _ek()
    with _lock:
        if _store is None:
            _store = EK.EKEventStore.alloc().init()
        status = EK.EKEventStore.authorizationStatusForEntityType_(kind)
        if status == 3:  # full access (4 = write-only, not enough to read)
            return _store
        if status in (1, 2):  # restricted / denied
            what = "Calendars" if kind == EVENT else "Reminders"
            raise ToolError(
                f"macOS has denied access to {what}. Allow it in System Settings > Privacy & Security > "
                f"{what} for {NAME}, then try again."
            )
        done = threading.Event()
        result: dict[str, Any] = {}

        def cb(granted, error):
            result["granted"] = bool(granted)
            result["error"] = error
            done.set()

        if kind == EVENT:
            _store.requestFullAccessToEventsWithCompletion_(cb)
        else:
            _store.requestFullAccessToRemindersWithCompletion_(cb)
        done.wait(120)
        if not result.get("granted"):
            raise ToolError("Access was not granted. Check System Settings > Privacy & Security.")
        _store = EK.EKEventStore.alloc().init()  # fresh store after grant
        return _store


def title_of(kind: int, item_id: str | None) -> str | None:
    """An event's or reminder's title for a question to the user. Never makes macOS ask for access."""
    try:
        if not item_id or _ek().EKEventStore.authorizationStatusForEntityType_(kind) != 3:
            return None
        return str(_item(store(kind), item_id).title() or "") or None
    except Exception:
        return None


def _nsdate(s: str):
    from Foundation import NSDate

    dt = _parse_dt(s)
    return NSDate.dateWithTimeIntervalSince1970_(dt.timestamp())


def _parse_dt(s: str) -> datetime:
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        raise ToolError(f"Could not read the date '{s}'. Use ISO format, e.g. 2026-12-09T14:30.")
    return dt if dt.tzinfo else dt.astimezone()


def _iso(nsdate) -> str | None:
    if nsdate is None:
        return None
    return datetime.fromtimestamp(nsdate.timeIntervalSince1970()).astimezone().isoformat(timespec="minutes")


def _calendars(st, kind: int, names: list[str] | None = None):
    cals = list(st.calendarsForEntityType_(kind))
    if names:
        wanted = {n.lower() for n in names}
        cals = [c for c in cals if c.title().lower() in wanted]
        if not cals:
            raise ToolError(f"No calendar/list named {', '.join(names)}.")
    return cals


def _event_dict(e) -> dict[str, Any]:
    return {
        "id": e.calendarItemIdentifier(),
        "title": e.title(),
        "start": _iso(e.startDate()),
        "end": _iso(e.endDate()),
        "all_day": bool(e.isAllDay()),
        "calendar": e.calendar().title() if e.calendar() else None,
        "location": e.location(),
        "notes": (e.notes() or "")[:2000] or None,
        "recurring": bool(e.hasRecurrenceRules()),
        "url": str(e.URL().absoluteString()) if e.URL() else None,
    }


def _rem_dict(r) -> dict[str, Any]:
    due = r.dueDateComponents()
    due_s = None
    if due is not None:
        d = due.date()
        if d is None:
            from Foundation import NSCalendar

            d = NSCalendar.currentCalendar().dateFromComponents_(due)
        due_s = _iso(d)
    return {
        "id": r.calendarItemIdentifier(),
        "title": r.title(),
        "list": r.calendar().title() if r.calendar() else None,
        "due": due_s,
        "completed": bool(r.isCompleted()),
        "priority": int(r.priority()),
        "notes": (r.notes() or "")[:2000] or None,
    }


def _fetch_reminders(st, predicate) -> list:
    done = threading.Event()
    out: list = []

    def cb(items):
        out.extend(items or [])
        done.set()

    st.fetchRemindersMatchingPredicate_completion_(predicate, cb)
    if not done.wait(60):
        raise ToolError("Reminders did not answer within 60s.")
    return out


def _item(st, item_id: str):
    item = st.calendarItemWithIdentifier_(item_id)
    if item is None:
        raise ToolError(f"No calendar item with id {item_id}.")
    return item


def _due_components(s: str):
    from Foundation import NSCalendar

    cal = NSCalendar.currentCalendar()
    units = (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)  # era excluded: Y M D h m
    return cal.components_fromDate_(units, _nsdate(s))


# ---------------------------------------------------------------- calendar tools

def register_calendar(mcp) -> None:
    @mcp.tool()
    def list_calendar_names() -> list[dict[str, Any]]:
        """List calendars (name, account, writable)."""
        st = store(EVENT)
        return [
            {"name": c.title(), "account": c.source().title() if c.source() else None, "writable": bool(c.allowsContentModifications())}
            for c in _calendars(st, EVENT)
        ]

    @mcp.tool()
    def list_calendar_events(
        start: str | None = None, end: str | None = None, calendars: list[str] | None = None, query: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        """List events between start and end (ISO dates; default: today to 7 days ahead).

        Repeating events are expanded into their occurrences. query filters by words in title/location/notes.
        """
        st = store(EVENT)
        s = _parse_dt(start) if start else datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        e = _parse_dt(end) if end else s + timedelta(days=7)
        from Foundation import NSDate

        pred = st.predicateForEventsWithStartDate_endDate_calendars_(
            NSDate.dateWithTimeIntervalSince1970_(s.timestamp()),
            NSDate.dateWithTimeIntervalSince1970_(e.timestamp()),
            _calendars(st, EVENT, calendars),
        )
        events = sorted(st.eventsMatchingPredicate_(pred) or [], key=lambda x: x.startDate().timeIntervalSince1970())
        rows = [_event_dict(x) for x in events]
        if query:
            terms = query.lower().split()
            rows = [r for r in rows if all(t in " ".join(str(r.get(k) or "") for k in ("title", "location", "notes")).lower() for t in terms)]
        return rows[:limit]

    @mcp.tool()
    def create_calendar_event(
        title: str,
        start: str,
        end: str | None = None,
        calendar: str | None = None,
        location: str | None = None,
        notes: str | None = None,
        all_day: bool = False,
        alert_minutes_before: int | None = None,
    ) -> dict[str, Any]:
        """Create a calendar event. end defaults to one hour after start."""
        EK = _ek()
        st = store(EVENT)
        ev = EK.EKEvent.eventWithEventStore_(st)
        ev.setTitle_(title)
        ev.setStartDate_(_nsdate(start))
        ev.setEndDate_(_nsdate(end) if end else _nsdate((_parse_dt(start) + timedelta(hours=1)).isoformat()))
        ev.setAllDay_(all_day)
        if location:
            ev.setLocation_(location)
        if notes:
            ev.setNotes_(notes)
        ev.setCalendar_(_calendars(st, EVENT, [calendar])[0] if calendar else st.defaultCalendarForNewEvents())
        if alert_minutes_before is not None:
            ev.addAlarm_(EK.EKAlarm.alarmWithRelativeOffset_(-60.0 * alert_minutes_before))
        ok, err = st.saveEvent_span_commit_error_(ev, 0, True, None)
        if not ok:
            raise ToolError(f"Could not save the event: {err}")
        return _event_dict(ev)

    @mcp.tool()
    def update_calendar_event(
        event_id: str,
        title: str | None = None,
        start: str | None = None,
        end: str | None = None,
        location: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Change an event's title, times, location or notes (for repeating events, this occurrence only)."""
        st = store(EVENT)
        ev = _item(st, event_id)
        if title is not None:
            ev.setTitle_(title)
        if start is not None:
            ev.setStartDate_(_nsdate(start))
        if end is not None:
            ev.setEndDate_(_nsdate(end))
        if location is not None:
            ev.setLocation_(location)
        if notes is not None:
            ev.setNotes_(notes)
        ok, err = st.saveEvent_span_commit_error_(ev, 0, True, None)
        if not ok:
            raise ToolError(f"Could not save the event: {err}")
        return _event_dict(ev)

    @mcp.tool()
    def delete_calendar_event(event_id: str) -> dict[str, Any]:
        """Delete an event (for repeating events, this occurrence only)."""
        st = store(EVENT)
        ev = _item(st, event_id)
        info = _event_dict(ev)
        ok, err = st.removeEvent_span_commit_error_(ev, 0, True, None)
        if not ok:
            raise ToolError(f"Could not delete the event: {err}")
        return {"deleted": info}


# ---------------------------------------------------------------- reminders tools

def register_reminders(mcp) -> None:
    @mcp.tool()
    def get_reminder_lists() -> list[dict[str, Any]]:
        """List reminder lists."""
        st = store(REMINDER)
        return [{"name": c.title(), "account": c.source().title() if c.source() else None} for c in _calendars(st, REMINDER)]

    @mcp.tool()
    def list_reminders(lists: list[str] | None = None, include_completed: bool = False, limit: int = 200) -> list[dict[str, Any]]:
        """List reminders, incomplete only by default, soonest due first."""
        st = store(REMINDER)
        cals = _calendars(st, REMINDER, lists)
        if include_completed:
            pred = st.predicateForRemindersInCalendars_(cals)
        else:
            pred = st.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(None, None, cals)
        rows = [_rem_dict(r) for r in _fetch_reminders(st, pred)]
        rows.sort(key=lambda r: (r["completed"], r["due"] or "9999"))
        return rows[:limit]

    @mcp.tool()
    def create_reminder(
        title: str, list_name: str | None = None, due: str | None = None, notes: str | None = None, priority: int = 0
    ) -> dict[str, Any]:
        """Create a reminder. due: ISO date-time (also sets an alert). priority: 0 none, 1 high, 5 medium, 9 low."""
        EK = _ek()
        st = store(REMINDER)
        r = EK.EKReminder.reminderWithEventStore_(st)
        r.setTitle_(title)
        r.setCalendar_(_calendars(st, REMINDER, [list_name])[0] if list_name else st.defaultCalendarForNewReminders())
        if due:
            r.setDueDateComponents_(_due_components(due))
            r.addAlarm_(EK.EKAlarm.alarmWithAbsoluteDate_(_nsdate(due)))
        if notes:
            r.setNotes_(notes)
        r.setPriority_(priority)
        ok, err = st.saveReminder_commit_error_(r, True, None)
        if not ok:
            raise ToolError(f"Could not save the reminder: {err}")
        return _rem_dict(r)

    @mcp.tool()
    def complete_reminder(reminder_id: str, completed: bool = True) -> dict[str, Any]:
        """Mark a reminder complete (or not)."""
        st = store(REMINDER)
        r = _item(st, reminder_id)
        r.setCompleted_(completed)
        ok, err = st.saveReminder_commit_error_(r, True, None)
        if not ok:
            raise ToolError(f"Could not save the reminder: {err}")
        return _rem_dict(r)

    @mcp.tool()
    def delete_reminder(reminder_id: str) -> dict[str, Any]:
        """Delete a reminder."""
        st = store(REMINDER)
        r = _item(st, reminder_id)
        info = _rem_dict(r)
        ok, err = st.removeReminder_commit_error_(r, True, None)
        if not ok:
            raise ToolError(f"Could not delete the reminder: {err}")
        return {"deleted": info}
