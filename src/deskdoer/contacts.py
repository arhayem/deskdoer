"""Contacts through Apple's Contacts framework."""

from __future__ import annotations

import threading
from typing import Any

from .common import NAME, ToolError

_store = None


def _cn():
    import Contacts

    return Contacts


def _get_store():
    global _store
    CN = _cn()
    status = CN.CNContactStore.authorizationStatusForEntityType_(0)
    if _store is None:
        _store = CN.CNContactStore.alloc().init()
    if status in (3, 4):  # authorized / limited
        return _store
    if status in (1, 2):
        raise ToolError(
            "macOS has denied access to Contacts. Allow it in System Settings > Privacy & Security > "
            f"Contacts for {NAME}."
        )
    done, res = threading.Event(), {}

    def cb(granted, err):
        res["ok"] = bool(granted)
        done.set()

    _store.requestAccessForEntityType_completionHandler_(0, cb)
    done.wait(120)
    if not res.get("ok"):
        raise ToolError("Contacts access was not granted.")
    return _store


def name_of(contact_id: str | None) -> str | None:
    """A contact's name for a question to the user. Never makes macOS ask for access."""
    try:
        if not contact_id or _cn().CNContactStore.authorizationStatusForEntityType_(0) not in (3, 4):
            return None
        c = _fetch(_get_store(), contact_id)
        return " ".join(x for x in (c.givenName(), c.familyName()) if x) or str(c.organizationName() or "") or None
    except Exception:
        return None


def _keys():
    CN = _cn()
    return [
        CN.CNContactIdentifierKey, CN.CNContactGivenNameKey, CN.CNContactFamilyNameKey,
        CN.CNContactOrganizationNameKey, CN.CNContactJobTitleKey, CN.CNContactEmailAddressesKey,
        CN.CNContactPhoneNumbersKey, CN.CNContactPostalAddressesKey, CN.CNContactBirthdayKey,
        CN.CNContactNicknameKey,  # (the Note field needs a special Apple entitlement, so it is skipped)
    ]


def _label(lbl) -> str | None:
    if not lbl:
        return None
    CN = _cn()
    return str(CN.CNLabeledValue.localizedStringForLabel_(lbl))


def _to_dict(c, full: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": c.identifier(),
        "name": " ".join(x for x in (c.givenName(), c.familyName()) if x) or c.organizationName(),
        "organization": c.organizationName() or None,
        "emails": [str(e.value()) for e in c.emailAddresses()],
        "phones": [str(p.value().stringValue()) for p in c.phoneNumbers()],
    }
    if full:
        d["job_title"] = c.jobTitle() or None
        d["nickname"] = c.nickname() or None
        d["emails"] = [{"label": _label(e.label()), "value": str(e.value())} for e in c.emailAddresses()]
        d["phones"] = [{"label": _label(p.label()), "value": str(p.value().stringValue())} for p in c.phoneNumbers()]
        d["addresses"] = [
            {
                "label": _label(a.label()),
                "street": a.value().street(), "city": a.value().city(),
                "postcode": a.value().postalCode(), "country": a.value().country(),
            }
            for a in c.postalAddresses()
        ]
        b = c.birthday()
        if b is not None:
            y = b.year()
            d["birthday"] = f"{'' if y > 9999 or y < 1 else str(y) + '-'}{b.month():02d}-{b.day():02d}"
    return d


def register(mcp) -> None:
    register_writes(mcp)

    @mcp.tool()
    def search_contacts(query: str, limit: int = 25) -> list[dict[str, Any]]:
        """Find contacts whose name, organisation, email or phone contains the query."""
        CN = _cn()
        st = _get_store()
        q = query.lower().strip()
        digits = "".join(ch for ch in q if ch.isdigit())
        out = []
        req = CN.CNContactFetchRequest.alloc().initWithKeysToFetch_(_keys())

        def visit(contact, stop):
            d = _to_dict(contact)
            hay = " ".join([d["name"] or "", d["organization"] or "", *d["emails"]]).lower()
            phone_hit = digits and len(digits) >= 4 and any(digits in "".join(ch for ch in p if ch.isdigit()) for p in d["phones"])
            if (q and q in hay) or phone_hit:
                out.append(d)

        ok, err = st.enumerateContactsWithFetchRequest_error_usingBlock_(req, None, visit)
        if not ok:
            raise ToolError(f"Contacts search failed: {err}")
        return out[:limit]

    @mcp.tool()
    def list_contacts(offset: int = 0, limit: int = 500, blank_name_only: bool = False) -> dict[str, Any]:
        """List every contact, sorted as Contacts stores them, a page at a time.

        blank_name_only: only cards with no first name, last name or company.
        Returns total (after filtering), the page and next_offset (null on the last page).
        """
        CN = _cn()
        st = _get_store()
        rows: list[dict[str, Any]] = []
        req = CN.CNContactFetchRequest.alloc().initWithKeysToFetch_(_keys())

        def visit(contact, stop):
            d = _to_dict(contact)
            if not blank_name_only or not (d["name"] or "").strip():
                rows.append(d)

        ok, err = st.enumerateContactsWithFetchRequest_error_usingBlock_(req, None, visit)
        if not ok:
            raise ToolError(f"Listing contacts failed: {err}")
        page = rows[max(offset, 0):max(offset, 0) + max(limit, 1)]
        nxt = offset + len(page)
        return {"total": len(rows), "contacts": page, "next_offset": nxt if nxt < len(rows) else None}

    @mcp.tool()
    def get_contact(contact_id: str) -> dict[str, Any]:
        """Full details of one contact (emails, phones, addresses, birthday)."""
        st = _get_store()
        c, err = st.unifiedContactWithIdentifier_keysToFetch_error_(contact_id, _keys(), None)
        if c is None:
            raise ToolError(f"No contact with id {contact_id}.")
        return _to_dict(c, full=True)


_LABELS = {"home": "CNLabelHome", "work": "CNLabelWork", "other": "CNLabelOther",
           "mobile": "CNLabelPhoneNumberMobile", "main": "CNLabelPhoneNumberMain", "iphone": "CNLabelPhoneNumberiPhone"}


def _label_const(name: str | None, default: str):
    CN = _cn()
    key = (name or default).strip().lower()
    if key not in _LABELS:
        raise ToolError(f"Unknown label '{name}'. Use one of: {', '.join(_LABELS)}.")
    return getattr(CN, _LABELS[key])


def _digits(s: str) -> str:
    return "".join(ch for ch in s if ch.isdigit())


def _fetch(st, contact_id: str):
    c, _err = st.unifiedContactWithIdentifier_keysToFetch_error_(contact_id, _keys(), None)
    if c is None:
        raise ToolError(f"No contact with id {contact_id}. Search again: ids can change when a card is edited.")
    return c


def _save(st, req, what: str) -> None:
    ok, err = st.executeSaveRequest_error_(req, None)
    if not ok:
        raise ToolError(f"Could not {what} the contact: {err}")


def register_writes(mcp) -> None:
    @mcp.tool()
    def update_contact(
        contact_id: str,
        given_name: str | None = None,
        family_name: str | None = None,
        organization: str | None = None,
        job_title: str | None = None,
        nickname: str | None = None,
        add_emails: list[str] | None = None,
        remove_emails: list[str] | None = None,
        add_phones: list[str] | None = None,
        remove_phones: list[str] | None = None,
        label: str | None = None,
    ) -> dict[str, Any]:
        """Change a contact. Only the fields you pass change; pass "" to clear a text field.

        remove_emails matches the address exactly (case ignored); remove_phones matches the digits.
        label applies to added emails and phones: home, work, other, mobile, main or iphone
        (default home for emails, mobile for phones). Returns the contact before and after.
        """
        CN = _cn()
        st = _get_store()
        c = _fetch(st, contact_id)
        before = _to_dict(c, full=True)
        m = c.mutableCopy()
        for value, setter in ((given_name, m.setGivenName_), (family_name, m.setFamilyName_),
                              (organization, m.setOrganizationName_), (job_title, m.setJobTitle_),
                              (nickname, m.setNickname_)):
            if value is not None:
                setter(value)

        if add_emails or remove_emails:
            drop = {e.strip().lower() for e in remove_emails or []}
            current = list(m.emailAddresses())
            missing = drop - {str(e.value()).lower() for e in current}
            if missing:
                raise ToolError(f"Not on this contact: {', '.join(sorted(missing))}. Nothing was changed.")
            kept = [e for e in current if str(e.value()).lower() not in drop]
            have = {str(e.value()).lower() for e in kept}
            for e in add_emails or []:
                if e.strip().lower() not in have:
                    kept.append(CN.CNLabeledValue.labeledValueWithLabel_value_(_label_const(label, "home"), e.strip()))
            m.setEmailAddresses_(kept)

        if add_phones or remove_phones:
            drop = {_digits(p) for p in remove_phones or [] if _digits(p)}
            current = list(m.phoneNumbers())
            missing = {d for d in drop if not any(_digits(str(p.value().stringValue())) == d for p in current)}
            if missing:
                raise ToolError(f"Not on this contact: {', '.join(sorted(missing))}. Nothing was changed.")
            kept = [p for p in current if _digits(str(p.value().stringValue())) not in drop]
            for p in add_phones or []:
                num = CN.CNPhoneNumber.phoneNumberWithStringValue_(p.strip())
                kept.append(CN.CNLabeledValue.labeledValueWithLabel_value_(_label_const(label, "mobile"), num))
            m.setPhoneNumbers_(kept)

        req = CN.CNSaveRequest.alloc().init()
        req.updateContact_(m)
        _save(st, req, "update")
        return {"before": before, "after": _to_dict(_fetch(st, m.identifier()), full=True)}

    @mcp.tool()
    def delete_contact(contact_id: str) -> dict[str, Any]:
        """Permanently delete a contact card. There is no Bin for contacts, so this can't be undone.

        Returns what was deleted, so it can be typed in again if needed.
        """
        CN = _cn()
        st = _get_store()
        c = _fetch(st, contact_id)
        info = _to_dict(c, full=True)
        req = CN.CNSaveRequest.alloc().init()
        req.deleteContact_(c.mutableCopy())
        _save(st, req, "delete")
        return {"deleted": info}
