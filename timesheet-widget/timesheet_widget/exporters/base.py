"""Exporter interface shared by the Outlook COM, Graph and .ics backends."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..models import TimeEntry


@dataclass
class Calendar:
    """One calendar the user can pick as the destination for an entry."""

    id: str
    name: str
    account: str = ""
    is_default: bool = False

    @property
    def label(self) -> str:
        base = f"{self.name} ({self.account})" if self.account else self.name
        return f"{base} - default" if self.is_default else base


@dataclass
class ExportOptions:
    """Everything the user can tweak in the export dialog."""

    subject: str
    start: object                    # datetime
    end: object                      # datetime
    body: str = ""
    categories: str = ""
    reminder_minutes: Optional[int] = None   # None = no reminder
    show_as: str = "busy"            # busy | free | tentative | oof
    private: bool = False


@dataclass
class ExportResult:
    ok: bool
    message: str
    reference: str = ""
    calendar_name: str = ""
    path: str = ""


class ExporterError(RuntimeError):
    """Raised when a backend cannot talk to its calendar service."""


class Exporter:
    """Base class: list the destinations, then write one event to one of them."""

    #: Stable key stored on entries and in settings.
    key: str = ""
    #: Human-readable name shown in the UI.
    name: str = ""
    #: Shown under the calendar picker to explain what this backend does.
    hint: str = ""

    def is_available(self) -> bool:
        raise NotImplementedError

    def unavailable_reason(self) -> str:
        return ""

    def list_calendars(self) -> list[Calendar]:
        raise NotImplementedError

    def export(self, entry: TimeEntry, calendar: Calendar, options: ExportOptions) -> ExportResult:
        raise NotImplementedError
