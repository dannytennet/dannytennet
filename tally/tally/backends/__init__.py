"""Ways of talking to Outlook.

Two implementations satisfy the same interface:

``GraphBackend``       Microsoft 365 cloud API. The better option: works when
                       Outlook is closed, reads server-side, and is what you
                       want for anything scheduled. Needs an Azure app
                       registration.

``OutlookComBackend``  Automates the copy of Outlook already installed on the
                       PC through COM. Needs no registration and no IT
                       approval, which matters on a managed corporate device,
                       but Outlook has to be running.

``get_backend`` picks one from config.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from ..models import SourceItem, TimeEntry


@runtime_checkable
class OutlookBackend(Protocol):
    """Everything Tally needs from Outlook, in five calls."""

    def connect(self) -> str:
        """Authenticate/attach. Returns the signed-in display name."""

    def sent_mail(self, start: datetime, end: datetime) -> list[SourceItem]:
        """Mail you sent in the window. This is Sent Items, not the Outbox."""

    def meetings(self, start: datetime, end: datetime) -> list[SourceItem]:
        """Calendar events in the window, excluding generated timesheet entries."""

    def ensure_timesheet_calendar(self, name: str) -> str:
        """Return the id of the timesheet calendar, creating it if needed."""

    def write_entry(self, entry: TimeEntry, calendar_id: str) -> str:
        """Create (or update) the calendar event for an entry. Returns event id."""


def get_backend(config, store=None) -> OutlookBackend:
    if config.backend == "outlook_com":
        from .outlook_com import OutlookComBackend

        return OutlookComBackend(config)
    from .graph import GraphBackend

    return GraphBackend(config)
