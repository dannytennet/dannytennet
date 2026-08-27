"""Configuration loading.

Two files live side by side in the app data directory
(``%APPDATA%\\Tally`` on Windows):

``config.yaml``  connection + behaviour settings
``rules.yaml``   how to map evidence onto clients/projects

Both are created from templates on first run so the app starts without any
editing, and both are plain YAML so they can be hand-tuned later.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from platformdirs import user_data_dir

APP_NAME = "Tally"


def data_dir() -> Path:
    """Where the database, token cache and config live."""
    override = os.environ.get("TALLY_HOME")
    p = Path(override) if override else Path(user_data_dir(APP_NAME, appauthor=False))
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class GraphConfig:
    """Microsoft Graph (Outlook 365 cloud) connection settings."""

    client_id: str = ""
    # "common" works for both work/school and personal accounts. Single-tenant
    # registrations should use the directory (tenant) ID instead.
    tenant_id: str = "common"
    scopes: list[str] = field(
        default_factory=lambda: ["User.Read", "Mail.Read", "Calendars.ReadWrite"]
    )
    # Device-code flow needs no redirect URI and no admin consent, which makes
    # it the least painful option on a locked-down corporate machine.
    auth_flow: str = "device_code"  # or "interactive"


@dataclass
class TrackingConfig:
    poll_seconds: int = 15
    # A gap longer than this splits one activity block into two.
    gap_tolerance_seconds: int = 90
    # Blocks shorter than this are noise (alt-tabbing) and get discarded.
    min_block_seconds: int = 60
    # No keyboard/mouse for this long and we stop counting the time.
    idle_threshold_seconds: int = 300
    # Window titles matching these are logged as the app name only, never the
    # title. Personal browsing and private documents stay out of the database.
    redact_title_patterns: list[str] = field(
        default_factory=lambda: [
            r"(?i)\b(bank|banking|payslip|salary|medical|health|password)\b",
            r"(?i)incognito|private browsing",
            r"(?i)whatsapp|signal|tinder|facebook|instagram",
        ]
    )
    # Applications that are never recorded at all.
    ignore_executables: list[str] = field(
        default_factory=lambda: ["lockapp.exe", "logonui.exe", "searchhost.exe"]
    )


@dataclass
class TimesheetConfig:
    # Calendar that receives the generated entries. Created if absent, so
    # generated entries never mix with real appointments.
    calendar_name: str = "Timesheet"
    # Round every entry up to a multiple of this many minutes (6 = tenths of
    # an hour, the usual professional-services increment).
    rounding_minutes: int = 6
    minimum_entry_minutes: int = 6
    # Entries shorter than this after merging are folded into their neighbour.
    merge_gap_minutes: int = 10
    workday_start: str = "07:00"
    workday_end: str = "20:00"
    default_project: str = "Unassigned"
    # Colour category stamped on generated events so they are obvious in Outlook.
    category: str = "Tally"
    # Ask before writing anything to the calendar.
    require_review: bool = True
    # Attribute otherwise-unassignable document work by matching its name
    # against the day's email and meeting subjects.
    link_documents: bool = True


@dataclass
class NarrativeConfig:
    """Optional LLM polish for entry descriptions."""

    mode: str = "template"          # "template" (offline) or "llm"
    model: str = "claude-sonnet-5"
    # Read from the ANTHROPIC_API_KEY environment variable if left blank.
    api_key: str = ""
    max_words: int = 30


@dataclass
class Config:
    backend: str = "graph"          # "graph" or "outlook_com"
    graph: GraphConfig = field(default_factory=GraphConfig)
    tracking: TrackingConfig = field(default_factory=TrackingConfig)
    timesheet: TimesheetConfig = field(default_factory=TimesheetConfig)
    narrative: NarrativeConfig = field(default_factory=NarrativeConfig)
    timezone: str = "local"

    @property
    def db_path(self) -> Path:
        return data_dir() / "tally.db"

    @property
    def rules_path(self) -> Path:
        return data_dir() / "rules.yaml"


def _merge(target: Any, source: dict[str, Any]) -> Any:
    """Overlay a parsed YAML mapping onto a dataclass instance."""
    for key, value in source.items():
        if not hasattr(target, key):
            continue
        current = getattr(target, key)
        if hasattr(current, "__dataclass_fields__") and isinstance(value, dict):
            _merge(current, value)
        else:
            setattr(target, key, value)
    return target


def config_path() -> Path:
    return data_dir() / "config.yaml"


def load_config(path: Path | None = None) -> Config:
    path = path or config_path()
    cfg = Config()
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
        _merge(cfg, raw)
    return cfg


def write_default_config(path: Path | None = None) -> Path:
    """Write a commented starter config. Never overwrites an existing file."""
    path = path or config_path()
    if path.exists():
        return path
    template = (Path(__file__).parent / "templates" / "config.yaml").read_text(
        encoding="utf-8"
    )
    path.write_text(template, encoding="utf-8")
    return path


def write_default_rules(path: Path | None = None) -> Path:
    cfg_rules = path or (data_dir() / "rules.yaml")
    if cfg_rules.exists():
        return cfg_rules
    template = (Path(__file__).parent / "templates" / "rules.yaml").read_text(
        encoding="utf-8"
    )
    cfg_rules.write_text(template, encoding="utf-8")
    return cfg_rules
