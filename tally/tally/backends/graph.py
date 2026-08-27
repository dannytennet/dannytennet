"""Microsoft Graph backend - reads Outlook 365 in the cloud.

Notes that matter when reading this code:

* The **Outbox** is a transient folder: a message sits there for a second or
  two before the transport moves it. Anything you actually want to bill for is
  in **Sent Items**, so that is what gets scanned.
* ``/me/calendarView`` is used rather than ``/events`` because it expands
  recurring series into actual occurrences, which is what a timesheet needs.
* Generated entries are stamped with an extended property so Tally can
  recognise its own events even if the local database is lost.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Iterator

import requests

from ..config import Config
from ..models import SourceItem, SourceKind, TimeEntry
from .auth import TokenProvider

GRAPH = "https://graph.microsoft.com/v1.0"

# Custom property namespace used to tag events Tally created.
FINGERPRINT_PROP = (
    "String {b1a7f4e0-1a3f-4c2e-9f1d-7c2a5f0c9b41} Name TallyFingerprint"
)


class GraphError(RuntimeError):
    pass


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: str) -> datetime:
    """Graph hands back naive ISO strings when a timezone is requested."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class GraphBackend:
    def __init__(self, config: Config, session: requests.Session | None = None):
        self.config = config
        self._tokens = TokenProvider(config)
        self._session = session or requests.Session()
        self._display_name = ""
        self._me_address = ""

    # --------------------------------------------------------------- plumbing

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._tokens.acquire()}",
            "Accept": "application/json",
            # Ask for everything in UTC so no local-time guessing is needed.
            "Prefer": 'outlook.timezone="UTC", outlook.body-content-type="text"',
        }

    def _request(self, method: str, url: str, **kwargs) -> dict[str, Any]:
        if not url.startswith("http"):
            url = f"{GRAPH}{url}"
        for attempt in range(4):
            response = self._session.request(
                method, url, headers=self._headers(), timeout=60, **kwargs
            )
            if response.status_code == 429 or response.status_code >= 500:
                # Graph throttles aggressively on mailbox reads; respect it.
                wait = int(response.headers.get("Retry-After", 2 ** attempt))
                time.sleep(min(wait, 30))
                continue
            if not response.ok:
                raise GraphError(
                    f"{method} {url} -> {response.status_code}: {response.text[:400]}"
                )
            return response.json() if response.content else {}
        raise GraphError(f"{method} {url} failed after retries")

    def _paged(self, url: str, params: dict[str, Any] | None = None) -> Iterator[dict]:
        """Follow @odata.nextLink until the collection is exhausted."""
        first = True
        while url:
            payload = self._request("GET", url, params=params if first else None)
            yield from payload.get("value", [])
            url = payload.get("@odata.nextLink", "")
            first = False

    # ---------------------------------------------------------------- account

    def connect(self) -> str:
        me = self._request("GET", "/me?$select=displayName,mail,userPrincipalName")
        self._display_name = me.get("displayName", "")
        self._me_address = (me.get("mail") or me.get("userPrincipalName") or "").lower()
        return self._display_name

    # ------------------------------------------------------------------- mail

    def sent_mail(self, start: datetime, end: datetime) -> list[SourceItem]:
        params = {
            "$filter": f"sentDateTime ge {_iso(start)} and sentDateTime lt {_iso(end)}",
            "$select": "id,subject,sentDateTime,toRecipients,ccRecipients,"
            "bodyPreview,categories,hasAttachments,webLink,conversationId",
            "$orderby": "sentDateTime asc",
            "$top": "100",
        }
        items: list[SourceItem] = []
        for msg in self._paged("/me/mailFolders/SentItems/messages", params):
            sent = _parse(msg["sentDateTime"])
            recipients = [
                r["emailAddress"]["address"]
                for key in ("toRecipients", "ccRecipients")
                for r in msg.get(key, [])
                if r.get("emailAddress", {}).get("address")
            ]
            items.append(
                SourceItem(
                    kind=SourceKind.EMAIL,
                    external_id=msg["id"],
                    start=sent,
                    end=sent,
                    subject=msg.get("subject") or "(no subject)",
                    participants=recipients,
                    preview=(msg.get("bodyPreview") or "")[:500],
                    categories=msg.get("categories", []),
                    organizer=self._me_address,
                    is_organizer=True,
                    attachments=["(attachment)"] if msg.get("hasAttachments") else [],
                    web_link=msg.get("webLink", ""),
                )
            )
        return items

    # --------------------------------------------------------------- calendar

    def meetings(self, start: datetime, end: datetime) -> list[SourceItem]:
        params = {
            "startDateTime": _iso(start),
            "endDateTime": _iso(end),
            "$select": "id,subject,start,end,attendees,organizer,categories,"
            "bodyPreview,isCancelled,showAs,isAllDay,webLink",
            "$orderby": "start/dateTime asc",
            "$top": "100",
        }
        items: list[SourceItem] = []
        category = self.config.timesheet.category
        for ev in self._paged("/me/calendarView", params):
            if ev.get("isCancelled") or ev.get("isAllDay"):
                continue
            # Never treat our own generated entries as evidence of work.
            if category in ev.get("categories", []):
                continue
            # "Free" blocks are placeholders, not attended meetings.
            if ev.get("showAs") in ("free", "workingElsewhere"):
                continue
            organizer = (
                ev.get("organizer", {}).get("emailAddress", {}).get("address", "").lower()
            )
            items.append(
                SourceItem(
                    kind=SourceKind.MEETING,
                    external_id=ev["id"],
                    start=_parse(ev["start"]["dateTime"]),
                    end=_parse(ev["end"]["dateTime"]),
                    subject=ev.get("subject") or "(untitled meeting)",
                    participants=[
                        a["emailAddress"]["address"]
                        for a in ev.get("attendees", [])
                        if a.get("emailAddress", {}).get("address")
                    ],
                    preview=(ev.get("bodyPreview") or "")[:500],
                    categories=ev.get("categories", []),
                    organizer=organizer,
                    is_organizer=organizer == self._me_address,
                    web_link=ev.get("webLink", ""),
                )
            )
        return items

    def _find_calendar(self, name: str) -> str:
        for cal in self._paged("/me/calendars", {"$select": "id,name"}):
            if cal.get("name", "").lower() == name.lower():
                return cal["id"]
        return ""

    def ensure_timesheet_calendar(self, name: str) -> str:
        existing = self._find_calendar(name)
        if existing:
            return existing
        created = self._request("POST", "/me/calendars", json={"name": name})
        return created["id"]

    # ---------------------------------------------------------------- writing

    def write_entry(self, entry: TimeEntry, calendar_id: str) -> str:
        body = {
            "subject": self._subject(entry),
            "start": {"dateTime": _iso(entry.start)[:-1], "timeZone": "UTC"},
            "end": {"dateTime": _iso(entry.end)[:-1], "timeZone": "UTC"},
            "body": {"contentType": "text", "content": self._body(entry)},
            "categories": [self.config.timesheet.category],
            # A timesheet record should not make you look busy to colleagues.
            "showAs": "free",
            "isReminderOn": False,
            "singleValueExtendedProperties": [
                {"id": FINGERPRINT_PROP, "value": entry.fingerprint}
            ],
        }
        if entry.event_id:
            updated = self._request(
                "PATCH", f"/me/events/{entry.event_id}", json=body
            )
            return updated.get("id", entry.event_id)
        created = self._request(
            "POST", f"/me/calendars/{calendar_id}/events", json=body
        )
        return created["id"]

    def _subject(self, entry: TimeEntry) -> str:
        bits = [b for b in (entry.code, entry.client or entry.project) if b]
        prefix = " ".join(bits)
        return f"{prefix} - {entry.narrative}" if prefix else entry.narrative

    def _body(self, entry: TimeEntry) -> str:
        lines = [
            entry.narrative,
            "",
            f"Project:   {entry.project}",
            f"Client:    {entry.client or '-'}",
            f"Code:      {entry.code or '-'}",
            f"Duration:  {entry.hours:.2f} h",
            f"Billable:  {'yes' if entry.billable else 'no'}",
            f"Confidence: {entry.confidence:.0%}",
            "",
            "Evidence:",
        ]
        for ev in entry.evidence:
            local_start = ev.start.astimezone()
            lines.append(f"  - [{local_start:%H:%M}] {ev.label}"
                         + (f" - {ev.detail}" if ev.detail else ""))
        lines += ["", f"Generated by Tally (id {entry.fingerprint[:12]})"]
        return "\n".join(lines)
