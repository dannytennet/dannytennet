"""Outlook desktop backend, driven over COM.

This is the escape hatch for a locked-down machine. It needs no Azure app
registration, no admin consent and no API permissions - it simply automates
the Outlook you already have signed in, the same way a VBA macro would. The
trade-offs are real: Outlook must be running, it is Windows-only, and it is
slower than Graph on a large mailbox.

COM speaks local time throughout, so every boundary in this file converts
between the UTC used internally and the naive local time Outlook expects.
"""

from __future__ import annotations

from datetime import datetime, timezone

from ..config import Config
from ..models import SourceItem, SourceKind, TimeEntry

# Outlook enumerations, spelled out so the code reads without a lookup table.
OL_FOLDER_SENT_MAIL = 5
OL_FOLDER_CALENDAR = 9
OL_APPOINTMENT_ITEM = 1
OL_BUSY_FREE = 0


class OutlookComError(RuntimeError):
    pass


def _to_local_naive(dt: datetime) -> datetime:
    return dt.astimezone().replace(tzinfo=None)


def _from_local(dt) -> datetime:
    """Convert a pywin32 COM time to aware UTC."""
    naive = datetime(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)
    return naive.astimezone().astimezone(timezone.utc)


def _restrict_format(dt: datetime) -> str:
    # Outlook's Restrict filter wants local time in the account's short format;
    # this ordering is accepted regardless of regional settings.
    return _to_local_naive(dt).strftime("%m/%d/%Y %H:%M %p")


class OutlookComBackend:
    def __init__(self, config: Config):
        self.config = config
        self._app = None
        self._ns = None
        self._me = ""

    # --------------------------------------------------------------- plumbing

    def _dispatch(self):
        try:
            import win32com.client  # type: ignore
        except ImportError as exc:  # pragma: no cover - Windows only
            raise OutlookComError(
                "The outlook_com backend needs pywin32. Install it with "
                "'pip install pywin32', or switch backend to 'graph'."
            ) from exc
        try:
            return win32com.client.Dispatch("Outlook.Application")
        except Exception as exc:  # pragma: no cover - Windows only
            raise OutlookComError(
                "Could not attach to Outlook. Make sure the Outlook desktop app "
                "is installed and running, then try again."
            ) from exc

    def connect(self) -> str:
        self._app = self._dispatch()
        self._ns = self._app.GetNamespace("MAPI")
        try:
            account = self._ns.Accounts.Item(1)
            self._me = str(account.SmtpAddress).lower()
            return str(account.DisplayName)
        except Exception:
            self._me = ""
            return "Outlook (desktop)"

    def _require(self):
        if self._ns is None:
            self.connect()
        return self._ns

    # ------------------------------------------------------------------- mail

    def sent_mail(self, start: datetime, end: datetime) -> list[SourceItem]:
        ns = self._require()
        folder = ns.GetDefaultFolder(OL_FOLDER_SENT_MAIL)
        items = folder.Items
        items.Sort("[SentOn]", True)
        query = (
            f"[SentOn] >= '{_restrict_format(start)}' "
            f"AND [SentOn] < '{_restrict_format(end)}'"
        )
        out: list[SourceItem] = []
        for item in items.Restrict(query):
            try:
                if getattr(item, "Class", 43) != 43:  # olMail
                    continue
                sent = _from_local(item.SentOn)
                recipients: list[str] = []
                for i in range(1, item.Recipients.Count + 1):
                    r = item.Recipients.Item(i)
                    address = getattr(r, "Address", "") or ""
                    # Internal recipients come back as X.500 paths; resolve.
                    if address.startswith("/"):
                        try:
                            address = r.AddressEntry.GetExchangeUser().PrimarySmtpAddress
                        except Exception:
                            address = str(r.Name)
                    if address:
                        recipients.append(str(address))
                out.append(
                    SourceItem(
                        kind=SourceKind.EMAIL,
                        external_id=str(item.EntryID),
                        start=sent,
                        end=sent,
                        subject=str(item.Subject or "(no subject)"),
                        participants=recipients,
                        preview=str(item.Body or "")[:500],
                        categories=[c.strip() for c in str(item.Categories or "").split(",") if c.strip()],
                        organizer=self._me,
                        is_organizer=True,
                        attachments=["(attachment)"] if item.Attachments.Count else [],
                    )
                )
            except Exception:
                # One unreadable message must not abort the whole scan.
                continue
        return out

    # --------------------------------------------------------------- calendar

    def meetings(self, start: datetime, end: datetime) -> list[SourceItem]:
        ns = self._require()
        folder = ns.GetDefaultFolder(OL_FOLDER_CALENDAR)
        items = folder.Items
        # Both of these are required, in this order, for recurring events to be
        # expanded into individual occurrences.
        items.IncludeRecurrences = True
        items.Sort("[Start]")
        query = (
            f"[Start] < '{_restrict_format(end)}' "
            f"AND [End] >= '{_restrict_format(start)}'"
        )
        out: list[SourceItem] = []
        for item in items.Restrict(query):
            try:
                if str(item.Categories or "").find(self.config.timesheet.category) >= 0:
                    continue  # our own generated entry
                if getattr(item, "AllDayEvent", False):
                    continue
                if getattr(item, "BusyStatus", 2) == OL_BUSY_FREE:
                    continue
                attendees = [
                    str(item.Recipients.Item(i).Name)
                    for i in range(1, item.Recipients.Count + 1)
                ]
                organizer = str(getattr(item, "Organizer", "") or "")
                out.append(
                    SourceItem(
                        kind=SourceKind.MEETING,
                        external_id=str(item.EntryID),
                        start=_from_local(item.Start),
                        end=_from_local(item.End),
                        subject=str(item.Subject or "(untitled meeting)"),
                        participants=attendees,
                        preview=str(item.Body or "")[:500],
                        categories=[c.strip() for c in str(item.Categories or "").split(",") if c.strip()],
                        organizer=organizer,
                        is_organizer=bool(self._me and organizer.lower() == self._me),
                    )
                )
            except Exception:
                continue
        return out

    def ensure_timesheet_calendar(self, name: str) -> str:
        ns = self._require()
        parent = ns.GetDefaultFolder(OL_FOLDER_CALENDAR)
        for i in range(1, parent.Folders.Count + 1):
            sub = parent.Folders.Item(i)
            if str(sub.Name).lower() == name.lower():
                return str(sub.EntryID)
        created = parent.Folders.Add(name, OL_FOLDER_CALENDAR)
        return str(created.EntryID)

    # ---------------------------------------------------------------- writing

    def write_entry(self, entry: TimeEntry, calendar_id: str) -> str:
        ns = self._require()
        folder = ns.GetFolderFromID(calendar_id)
        appointment = folder.Items.Add(OL_APPOINTMENT_ITEM)
        appointment.Subject = self._subject(entry)
        appointment.Start = _to_local_naive(entry.start)
        appointment.Duration = int(round(entry.duration.total_seconds() / 60))
        appointment.Body = self._body(entry)
        appointment.Categories = self.config.timesheet.category
        appointment.BusyStatus = OL_BUSY_FREE
        appointment.ReminderSet = False
        # Survives loss of the local database - this is how a re-scan knows the
        # entry already exists in Outlook.
        appointment.BillingInformation = f"tally:{entry.fingerprint}"
        appointment.Save()
        return str(appointment.EntryID)

    def _subject(self, entry: TimeEntry) -> str:
        bits = [b for b in (entry.code, entry.client or entry.project) if b]
        prefix = " ".join(bits)
        return f"{prefix} - {entry.narrative}" if prefix else entry.narrative

    def _body(self, entry: TimeEntry) -> str:
        lines = [
            entry.narrative,
            "",
            f"Project:  {entry.project}",
            f"Client:   {entry.client or '-'}",
            f"Code:     {entry.code or '-'}",
            f"Duration: {entry.hours:.2f} h",
            f"Billable: {'yes' if entry.billable else 'no'}",
            "",
            "Evidence:",
        ]
        for ev in entry.evidence:
            lines.append(f"  - [{ev.start.astimezone():%H:%M}] {ev.label}"
                         + (f" - {ev.detail}" if ev.detail else ""))
        lines += ["", f"Generated by Tally (id {entry.fingerprint[:12]})"]
        return "\n".join(lines)
