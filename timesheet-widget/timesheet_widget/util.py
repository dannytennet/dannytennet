"""Small helpers shared across the app: time formatting, rounding, paths."""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from . import APP_NAME


def now_local() -> datetime:
    """Current time, timezone-aware, in the machine's local timezone."""
    return datetime.now().astimezone()


def as_local(dt: datetime) -> datetime:
    """Attach the local timezone to a naive datetime, or convert an aware one."""
    if dt.tzinfo is None:
        return dt.astimezone()
    return dt.astimezone()


def format_dt(dt: Optional[datetime]) -> Optional[str]:
    return None if dt is None else as_local(dt).isoformat(timespec="seconds")


def parse_dt(value) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return as_local(value)
    return as_local(datetime.fromisoformat(value))


def to_utc(dt: datetime) -> datetime:
    return as_local(dt).astimezone(timezone.utc)


def round_dt(dt: datetime, minutes: int, mode: str = "nearest") -> datetime:
    """Round ``dt`` to a multiple of ``minutes`` (``nearest``/``up``/``down``)."""
    if minutes <= 1:
        return dt.replace(second=0, microsecond=0)
    anchor = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    step = minutes * 60
    offset = (dt - anchor).total_seconds()
    if mode == "up":
        steps = -(-offset // step)
    elif mode == "down":
        steps = offset // step
    else:
        steps = (offset + step / 2) // step
    return anchor + timedelta(seconds=steps * step)


def round_entry_times(start: datetime, end: datetime, minutes: int) -> tuple[datetime, datetime]:
    """Snap an entry to a rounding step.

    The start moves to the nearest step and the duration is rounded up to a whole
    number of steps (never below one), so a 32-minute stretch of work with
    15-minute rounding is logged as 45 minutes rather than being stretched by
    wherever it happened to fall in the hour.
    """
    if minutes <= 1:
        return start.replace(second=0, microsecond=0), end.replace(second=0, microsecond=0)
    rounded_start = round_dt(start, minutes)
    step = timedelta(minutes=minutes)
    worked = max(end - start, timedelta())
    steps = max(1, -(-int(worked.total_seconds()) // int(step.total_seconds())))
    return rounded_start, rounded_start + steps * step


def format_duration(delta: timedelta) -> str:
    """``1:05:09`` style clock text used by the running timer."""
    total = max(0, int(delta.total_seconds()))
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def format_hm(delta: timedelta) -> str:
    """``2h 15m`` style text used in lists and summaries."""
    total = max(0, int(round(delta.total_seconds() / 60)))
    hours, minutes = divmod(total, 60)
    if hours and minutes:
        return f"{hours}h {minutes:02d}m"
    if hours:
        return f"{hours}h"
    return f"{minutes}m"


def data_dir() -> Path:
    """Per-user directory holding tasks, entries and settings."""
    override = os.environ.get("TIMESHEET_WIDGET_HOME")
    if override:
        path = Path(override)
    elif sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        path = Path(base) / "TimesheetWidget"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "TimesheetWidget"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        path = Path(base) / "TimesheetWidget"
    path.mkdir(parents=True, exist_ok=True)
    return path


def export_dir() -> Path:
    """Where generated .ics files land."""
    path = data_dir() / "ics"
    path.mkdir(parents=True, exist_ok=True)
    return path


def open_with_default_app(path: Path) -> None:
    """Hand a file to the OS so Outlook (or the default handler) opens it."""
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        import subprocess

        subprocess.Popen(["open", str(path)])
    else:
        import subprocess

        subprocess.Popen(["xdg-open", str(path)])


def app_title() -> str:
    return APP_NAME


def parse_date_input(text: str) -> datetime:
    """Accept ``2026-08-27``, ``27/08/2026``, ``27-08``, ``today``, ``yesterday``."""
    text = text.strip().lower()
    today = now_local().replace(hour=0, minute=0, second=0, microsecond=0)
    if text in ("", "today"):
        return today
    if text == "yesterday":
        return today - timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d/%m", "%d-%m"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if "%Y" not in fmt and "%y" not in fmt:
            parsed = parsed.replace(year=today.year)
        return parsed.replace(tzinfo=today.tzinfo)
    raise ValueError(f"'{text}' is not a date I understand (try 2026-08-27 or 27/08/2026).")


def parse_time_input(text: str) -> tuple[int, int]:
    """Accept ``9:05``, ``0905``, ``9``, ``9am``, ``2.30pm`` and return (hour, minute)."""
    raw = text.strip().lower().replace(" ", "")
    if not raw:
        raise ValueError("Enter a time, for example 09:30.")
    suffix = ""
    if raw.endswith("am") or raw.endswith("pm"):
        suffix, raw = raw[-2:], raw[:-2]
    raw = raw.replace(".", ":")
    if ":" in raw:
        hours_text, _, minutes_text = raw.partition(":")
    elif len(raw) == 4 and raw.isdigit():
        hours_text, minutes_text = raw[:2], raw[2:]
    else:
        hours_text, minutes_text = raw, "0"
    try:
        hours, minutes = int(hours_text), int(minutes_text or 0)
    except ValueError:
        raise ValueError(f"'{text}' is not a time (try 09:30 or 2:15pm).") from None
    if suffix == "pm" and hours < 12:
        hours += 12
    if suffix == "am" and hours == 12:
        hours = 0
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"'{text}' is not a valid time of day.")
    return hours, minutes


def combine(date: datetime, time_text: str) -> datetime:
    hours, minutes = parse_time_input(time_text)
    return date.replace(hour=hours, minute=minutes, second=0, microsecond=0)


def parse_duration_input(text: str) -> timedelta:
    """Accept ``90``, ``1:30``, ``1h30``, ``1h 30m``, ``45m``, ``1.5h``."""
    raw = text.strip().lower().replace(" ", "")
    if not raw:
        raise ValueError("Enter a duration, for example 45m or 1:30.")
    if ":" in raw:
        hours_text, _, minutes_text = raw.partition(":")
        return timedelta(hours=int(hours_text or 0), minutes=int(minutes_text or 0))
    match = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+)m?)?", raw)
    if not match or not any(match.groups()):
        raise ValueError(f"'{text}' is not a duration (try 45m, 1h30 or 1:30).")
    hours = float(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    total = timedelta(hours=hours, minutes=minutes)
    if total <= timedelta():
        raise ValueError("Duration must be greater than zero.")
    return total


def preset_range(name: str, today: Optional[datetime] = None) -> Optional[tuple[datetime, datetime]]:
    """The (first day, last day) a named export preset covers, both inclusive.

    Weeks run Monday to Sunday. Returns ``None`` for names with no fixed range
    ("All entries", "Custom range").
    """
    day = (today or now_local()).replace(hour=0, minute=0, second=0, microsecond=0)
    if name == "Today":
        return day, day
    if name == "This week":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=6)
    if name == "Last week":
        start = day - timedelta(days=day.weekday() + 7)
        return start, start + timedelta(days=6)
    if name == "This month":
        first = day.replace(day=1)
        next_month = (first + timedelta(days=32)).replace(day=1)
        return first, next_month - timedelta(days=1)
    if name == "Last month":
        end = day.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    return None
