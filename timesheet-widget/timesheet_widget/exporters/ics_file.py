"""Fallback backend: write a standards-compliant .ics and let Outlook open it.

Works on every platform with no setup. Outlook opens the file as an appointment;
the user saves it into whichever calendar they want (in Outlook desktop:
``Save & Close``, or ``File > Move > Other Folder`` to pick a different one).
"""

from __future__ import annotations

import platform
import re
from datetime import datetime
from pathlib import Path

from ..models import TimeEntry
from ..util import export_dir, now_local, open_with_default_app, to_utc
from .base import Calendar, Exporter, ExportOptions, ExportResult

BUSY_STATUS = {"busy": "BUSY", "free": "FREE", "tentative": "TENTATIVE", "oof": "OOF"}
TRANSPARENCY = {"busy": "OPAQUE", "free": "TRANSPARENT", "tentative": "OPAQUE", "oof": "OPAQUE"}


def escape_text(value: str) -> str:
    """Escape per RFC 5545 (backslash, semicolon, comma, newline)."""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def fold(line: str) -> str:
    """Fold long content lines to 75 octets, continuation lines start with a space."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks, current = [], b""
    for char in line:
        char_bytes = char.encode("utf-8")
        limit = 75 if not chunks else 74
        if len(current) + len(char_bytes) > limit:
            chunks.append(current)
            current = b""
        current += char_bytes
    chunks.append(current)
    head = chunks[0].decode("utf-8")
    tail = "".join("\r\n " + chunk.decode("utf-8") for chunk in chunks[1:])
    return head + tail


def stamp(value: datetime) -> str:
    return to_utc(value).strftime("%Y%m%dT%H%M%SZ")


def build_ics(entry: TimeEntry, options: ExportOptions) -> str:
    """Render a single-event VCALENDAR for ``entry``."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Timesheet Widget//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{entry.id}@timesheet-widget",
        f"DTSTAMP:{stamp(now_local())}",
        f"DTSTART:{stamp(options.start)}",
        f"DTEND:{stamp(options.end)}",
        f"SUMMARY:{escape_text(options.subject)}",
    ]
    if options.body:
        lines.append(f"DESCRIPTION:{escape_text(options.body)}")
    if options.categories:
        categories = ",".join(escape_text(c.strip()) for c in options.categories.split(",") if c.strip())
        if categories:
            lines.append(f"CATEGORIES:{categories}")
    show_as = options.show_as if options.show_as in BUSY_STATUS else "busy"
    lines.append(f"TRANSP:{TRANSPARENCY[show_as]}")
    lines.append(f"X-MICROSOFT-CDO-BUSYSTATUS:{BUSY_STATUS[show_as]}")
    lines.append(f"CLASS:{'PRIVATE' if options.private else 'PUBLIC'}")
    if options.reminder_minutes is not None and options.reminder_minutes >= 0:
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{escape_text(options.subject)}",
            f"TRIGGER:-PT{int(options.reminder_minutes)}M",
            "END:VALARM",
        ]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def safe_filename(text: str) -> str:
    cleaned = re.sub(r"[^\w\- ]+", "", text).strip().replace(" ", "_")
    return (cleaned or "time-entry")[:60]


class IcsExporter(Exporter):
    key = "ics"
    name = "Outlook via .ics file"
    hint = (
        "Creates a calendar file and opens it in Outlook. Choose the calendar in "
        "Outlook when you save the appointment."
    )

    def __init__(self, open_after_export: bool = True) -> None:
        self.open_after_export = open_after_export

    def is_available(self) -> bool:
        return True

    def list_calendars(self) -> list[Calendar]:
        return [
            Calendar(id="open", name="Open in Outlook (pick calendar on save)", is_default=True),
            Calendar(id="file", name="Just save the .ics file"),
        ]

    def export(self, entry: TimeEntry, calendar: Calendar, options: ExportOptions) -> ExportResult:
        content = build_ics(entry, options)
        target: Path = export_dir() / f"{options.start.strftime('%Y%m%d-%H%M')}-{safe_filename(options.subject)}.ics"
        target.write_text(content, encoding="utf-8")
        opened = False
        if calendar.id == "open" and self.open_after_export:
            try:
                open_with_default_app(target)
                opened = True
            except OSError as exc:  # pragma: no cover - depends on desktop session
                return ExportResult(
                    ok=True,
                    message=f"Saved {target.name}, but could not open it automatically ({exc}).",
                    path=str(target),
                    calendar_name=calendar.name,
                )
        message = (
            "Opened in your calendar app - save it to the calendar you want."
            if opened
            else f"Saved {target.name}."
        )
        if opened and platform.system() not in {"Windows", "Darwin"}:
            message = f"Saved and opened {target.name}."
        return ExportResult(
            ok=True,
            message=message,
            reference=str(target),
            calendar_name=calendar.name,
            path=str(target),
        )
