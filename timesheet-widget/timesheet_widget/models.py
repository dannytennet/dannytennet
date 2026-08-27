"""Core data types: tasks and time entries."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Any, Optional

from .util import parse_dt, format_dt, now_local


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class Task:
    """A piece of work the user can time against."""

    name: str
    id: str = field(default_factory=new_id)
    project: str = ""
    #: Remembered calendar for this task, as "<backend>:<calendar id>".
    default_calendar: str = ""
    categories: str = ""
    archived: bool = False

    @property
    def label(self) -> str:
        return f"{self.project} / {self.name}" if self.project else self.name

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Task":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class TimeEntry:
    """A completed block of work, ready to be exported to a calendar."""

    start: datetime
    end: datetime
    task_id: str = ""
    task_name: str = ""
    description: str = ""
    notes: str = ""
    id: str = field(default_factory=new_id)
    created: datetime = field(default_factory=now_local)
    #: Populated once the entry has been pushed to a calendar.
    exported_at: Optional[datetime] = None
    export_backend: str = ""
    export_calendar: str = ""
    export_ref: str = ""

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    @property
    def minutes(self) -> int:
        return max(0, int(round(self.duration.total_seconds() / 60)))

    @property
    def hours(self) -> float:
        return round(self.duration.total_seconds() / 3600, 2)

    @property
    def subject(self) -> str:
        """The calendar subject line for this entry."""
        parts = [p for p in (self.task_name, self.description) if p.strip()]
        return " - ".join(parts) if parts else "Time entry"

    @property
    def exported(self) -> bool:
        return self.exported_at is not None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("start", "end", "created", "exported_at"):
            data[key] = format_dt(data[key])
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TimeEntry":
        known = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in data.items() if k in known}
        for key in ("start", "end", "created", "exported_at"):
            if key in clean:
                clean[key] = parse_dt(clean[key])
        clean.setdefault("created", now_local())
        return cls(**clean)
