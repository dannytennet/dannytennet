"""JSON-backed store for tasks, entries, settings and the running timer.

Everything lives in a single file in the user's data directory so the widget
has no install-time dependencies and the data is easy to back up or edit.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

from .models import Task, TimeEntry
from .util import data_dir, format_dt, now_local, parse_dt

SCHEMA_VERSION = 1

DEFAULT_SETTINGS: dict[str, Any] = {
    # "auto" picks the best available backend: Outlook COM, then Graph, then ICS.
    "export_backend": "auto",
    "round_to_minutes": 15,
    "default_reminder_minutes": 0,
    "show_as": "busy",           # busy | free | tentative | oof
    "private_events": False,
    "open_ics_after_export": True,
    "prompt_export_after_stop": True,
    "always_on_top": True,
    "appearance": "system",       # system | light | dark
    "graph_client_id": "",
    "graph_tenant": "common",
    "last_calendar": "",         # "<backend>:<calendar id>"
    "window_geometry": "",
    "compact_mode": False,
    "compact_pinned": True,
    "compact_geometry": "",
}


class Store:
    """Loads, mutates and saves the widget's whole state."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else data_dir() / "timesheet.json"
        self.tasks: list[Task] = []
        self.entries: list[TimeEntry] = []
        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.running: Optional[dict[str, Any]] = None
        self.load()

    # ------------------------------------------------------------------ io
    def load(self) -> None:
        if not self.path.exists():
            self._seed_examples()
            self.save()
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._backup_corrupt_file()
            self._seed_examples()
            self.save()
            return
        self.tasks = [Task.from_dict(t) for t in raw.get("tasks", [])]
        self.entries = [TimeEntry.from_dict(e) for e in raw.get("entries", [])]
        self.settings = {**DEFAULT_SETTINGS, **raw.get("settings", {})}
        self.running = raw.get("running") or None

    def save(self) -> None:
        payload = {
            "schema": SCHEMA_VERSION,
            "tasks": [t.to_dict() for t in self.tasks],
            "entries": [e.to_dict() for e in self.entries],
            "settings": self.settings,
            "running": self.running,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file first so a crash mid-save can't lose the data.
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _backup_corrupt_file(self) -> None:
        stamp = now_local().strftime("%Y%m%d-%H%M%S")
        try:
            self.path.replace(self.path.with_suffix(f".corrupt-{stamp}.json"))
        except OSError:
            pass

    def _seed_examples(self) -> None:
        """A fresh data file starts with the Bill of Quantities claim items."""
        self.tasks = [Task(name=t["name"], categories=t.get("categories", ""))
                      for t in self._boq_entries()]
        if not self.tasks:  # pragma: no cover - only if the generated list is removed
            self.tasks = [Task(name="Deep work")]

    @staticmethod
    def _boq_entries() -> list[dict[str, str]]:
        try:
            from .boq_tasks import TASKS
        except ImportError:  # pragma: no cover
            return []
        return TASKS

    def add_missing_boq_tasks(self) -> int:
        """Add BOQ claim items that are not in the task list yet.

        Existing tasks (and archived ones) are left alone, so running this
        repeatedly - or after pruning the list down - never duplicates.
        Returns how many tasks were added.
        """
        known = {t.name.lower() for t in self.tasks}
        added = 0
        for entry in self._boq_entries():
            if entry["name"].lower() in known:
                continue
            self.tasks.append(Task(name=entry["name"],
                                   categories=entry.get("categories", "")))
            added += 1
        if added:
            self.save()
        return added

    # --------------------------------------------------------------- tasks
    def active_tasks(self) -> list[Task]:
        return [t for t in self.tasks if not t.archived]

    def task_by_id(self, task_id: str) -> Optional[Task]:
        return next((t for t in self.tasks if t.id == task_id), None)

    def add_task(self, task: Task) -> Task:
        self.tasks.append(task)
        self.save()
        return task

    def update_task(self, task: Task) -> None:
        for index, existing in enumerate(self.tasks):
            if existing.id == task.id:
                self.tasks[index] = task
                break
        self.save()

    def remove_task(self, task_id: str) -> None:
        """Drop a task, or archive it when entries still reference it."""
        task = self.task_by_id(task_id)
        if task is None:
            return
        if any(e.task_id == task_id for e in self.entries):
            task.archived = True
        else:
            self.tasks = [t for t in self.tasks if t.id != task_id]
        self.save()

    # ------------------------------------------------------------- entries
    def add_entry(self, entry: TimeEntry) -> TimeEntry:
        self.entries.append(entry)
        self.entries.sort(key=lambda e: e.start, reverse=True)
        self.save()
        return entry

    def update_entry(self, entry: TimeEntry) -> None:
        for index, existing in enumerate(self.entries):
            if existing.id == entry.id:
                self.entries[index] = entry
                break
        self.entries.sort(key=lambda e: e.start, reverse=True)
        self.save()

    def entry_by_id(self, entry_id: str) -> Optional[TimeEntry]:
        return next((e for e in self.entries if e.id == entry_id), None)

    def remove_entry(self, entry_id: str) -> None:
        self.entries = [e for e in self.entries if e.id != entry_id]
        self.save()

    def recent_entries(self, limit: int = 25) -> list[TimeEntry]:
        return sorted(self.entries, key=lambda e: e.start, reverse=True)[:limit]

    def entries_between(self, start: datetime, end: datetime) -> list[TimeEntry]:
        return [e for e in self.entries if start <= e.start < end]

    def total_between(self, start: datetime, end: datetime) -> timedelta:
        return sum((e.duration for e in self.entries_between(start, end)), timedelta())

    def today_total(self) -> timedelta:
        start = now_local().replace(hour=0, minute=0, second=0, microsecond=0)
        return self.total_between(start, start + timedelta(days=1))

    def week_total(self) -> timedelta:
        today = now_local().replace(hour=0, minute=0, second=0, microsecond=0)
        start = today - timedelta(days=today.weekday())
        return self.total_between(start, start + timedelta(days=7))

    # ------------------------------------------------------------ settings
    def get(self, key: str, default: Any = None) -> Any:
        return self.settings.get(key, DEFAULT_SETTINGS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self.settings[key] = value
        self.save()

    def update_settings(self, values: dict[str, Any]) -> None:
        self.settings.update(values)
        self.save()

    # ------------------------------------------------- running timer state
    def start_running(self, task: Optional[Task], description: str = "") -> dict[str, Any]:
        self.running = {
            "task_id": task.id if task else "",
            "task_name": task.label if task else (description or "Untitled"),
            "description": description,
            "start": format_dt(now_local()),
        }
        self.save()
        return self.running

    def running_since(self) -> Optional[datetime]:
        if not self.running:
            return None
        return parse_dt(self.running.get("start"))

    def clear_running(self) -> None:
        self.running = None
        self.save()


def csv_rows(entries: Iterable[TimeEntry]) -> list[list[str]]:
    """Flatten entries for CSV export (used by the 'Export CSV' action)."""
    rows = [["Date", "Start", "End", "Hours", "Task", "Description", "Notes", "Calendar"]]
    for entry in sorted(entries, key=lambda e: e.start):
        rows.append(
            [
                entry.start.strftime("%Y-%m-%d"),
                entry.start.strftime("%H:%M"),
                entry.end.strftime("%H:%M"),
                f"{entry.hours:.2f}",
                entry.task_name,
                entry.description,
                entry.notes.replace("\n", " "),
                entry.export_calendar,
            ]
        )
    return rows
