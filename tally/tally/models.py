"""Core value types shared by every layer of the app.

Everything here is plain data with no I/O, so the matching and sessionising
logic can be unit-tested without Windows, Outlook or a network connection.
All datetimes are timezone-aware UTC.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any


class SourceKind(str, Enum):
    """Where a piece of evidence came from."""

    EMAIL = "email"
    MEETING = "meeting"
    ACTIVITY = "activity"


class EntryStatus(str, Enum):
    PENDING = "pending"       # suggested, not yet reviewed
    ACCEPTED = "accepted"     # approved and written to the calendar
    REJECTED = "rejected"     # dismissed; remembered so we stop re-suggesting
    WRITTEN = "written"       # confirmed present in Outlook


@dataclass(frozen=True)
class ActivitySample:
    """One poll of the foreground window."""

    ts: datetime
    app: str                      # friendly name, e.g. "Word"
    exe: str                      # winword.exe
    window_title: str
    document: str | None = None   # resolved file name or path, when known
    url: str | None = None        # browser address, when the extension/UIA finds one
    idle_seconds: float = 0.0

    @property
    def is_idle(self) -> bool:
        return self.idle_seconds >= 60


@dataclass
class ActivityBlock:
    """A contiguous stretch of work on one app/document."""

    start: datetime
    end: datetime
    app: str
    exe: str
    title: str
    document: str | None = None
    url: str | None = None
    sample_count: int = 0
    titles: list[str] = field(default_factory=list)

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    @property
    def minutes(self) -> float:
        return self.duration.total_seconds() / 60.0


@dataclass
class SourceItem:
    """An email or meeting pulled from Outlook.

    ``start``/``end`` bound the time the item occupies on the timeline. For a
    sent email the two are equal (a point in time); the drafting effort that
    led up to it is inferred separately from activity blocks.
    """

    kind: SourceKind
    external_id: str
    start: datetime
    end: datetime
    subject: str
    participants: list[str] = field(default_factory=list)
    preview: str = ""
    categories: list[str] = field(default_factory=list)
    organizer: str = ""
    is_organizer: bool = False
    attachments: list[str] = field(default_factory=list)
    web_link: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    @property
    def domains(self) -> list[str]:
        out = []
        for p in self.participants:
            if "@" in p:
                d = p.rsplit("@", 1)[1].lower().strip(">").strip()
                if d and d not in out:
                    out.append(d)
        return out


@dataclass
class Evidence:
    """A single justification attached to a suggested time entry."""

    kind: SourceKind
    label: str
    start: datetime
    end: datetime
    detail: str = ""
    ref: str = ""   # external id / document path, for traceability
    # True when this line explains *why* an entry was attributed rather than
    # being the work itself - a related item found by name, not something you
    # actually did in this slot.
    inferred: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "label": self.label,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "detail": self.detail,
            "ref": self.ref,
            "inferred": self.inferred,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Evidence":
        return cls(
            kind=SourceKind(d["kind"]),
            label=d["label"],
            start=datetime.fromisoformat(d["start"]),
            end=datetime.fromisoformat(d["end"]),
            detail=d.get("detail", ""),
            ref=d.get("ref", ""),
            inferred=d.get("inferred", False),
        )


@dataclass
class TimeEntry:
    """A proposed (or confirmed) line on the timesheet."""

    start: datetime
    end: datetime
    project: str = "Unassigned"
    client: str = ""
    code: str = ""                     # matter / cost-centre / job code
    narrative: str = ""
    billable: bool = True
    confidence: float = 0.0            # 0..1
    status: EntryStatus = EntryStatus.PENDING
    evidence: list[Evidence] = field(default_factory=list)
    fingerprint: str = ""              # stable id used to avoid duplicates
    event_id: str = ""                 # Outlook event id once written
    id: int | None = None

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    @property
    def hours(self) -> float:
        return self.duration.total_seconds() / 3600.0

    def evidence_json(self) -> str:
        return json.dumps([e.to_dict() for e in self.evidence])
