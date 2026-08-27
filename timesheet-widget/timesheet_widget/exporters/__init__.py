"""Calendar backends and the small registry the UI talks to."""

from __future__ import annotations

from typing import Callable, Optional

from .base import Calendar, Exporter, ExporterError, ExportOptions, ExportResult
from .graph import GraphExporter
from .ics_file import IcsExporter, build_ics
from .outlook_com import OutlookComExporter

__all__ = [
    "Calendar",
    "Exporter",
    "ExporterError",
    "ExportOptions",
    "ExportResult",
    "GraphExporter",
    "IcsExporter",
    "OutlookComExporter",
    "build_ics",
    "build_exporters",
    "pick_backend",
]


def build_exporters(settings, prompt_device_code: Optional[Callable[[str, str], None]] = None) -> dict[str, Exporter]:
    """Instantiate every backend, configured from the user's settings."""
    return {
        OutlookComExporter.key: OutlookComExporter(),
        GraphExporter.key: GraphExporter(
            client_id=settings.get("graph_client_id", ""),
            tenant=settings.get("graph_tenant", "common"),
            prompt_device_code=prompt_device_code,
        ),
        IcsExporter.key: IcsExporter(
            open_after_export=bool(settings.get("open_ics_after_export", True))
        ),
    }


def pick_backend(exporters: dict[str, Exporter], preference: str) -> Exporter:
    """Resolve the configured backend, falling back to whatever works here."""
    if preference and preference != "auto":
        exporter = exporters.get(preference)
        if exporter is not None:
            return exporter
    for key in (OutlookComExporter.key, GraphExporter.key, IcsExporter.key):
        exporter = exporters.get(key)
        if exporter is not None and exporter.is_available():
            return exporter
    return exporters[IcsExporter.key]
