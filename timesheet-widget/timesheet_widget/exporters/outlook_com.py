"""Windows backend: talk to the installed Outlook desktop client over COM.

This is the best experience on Windows - the widget can list every calendar
folder across every connected mailbox and write the appointment straight into
the one the user picks, with no file handling and no sign-in.

Requires ``pywin32`` (``pip install pywin32``) and Outlook desktop.
"""

from __future__ import annotations

import sys
from typing import Any

from ..models import TimeEntry
from .base import Calendar, Exporter, ExporterError, ExportOptions, ExportResult

OL_FOLDER_CALENDAR = 9
OL_APPOINTMENT_ITEM = 1
BUSY_STATUS = {"free": 0, "tentative": 1, "busy": 2, "oof": 3}
OL_SENSITIVITY_PRIVATE = 2


def _import_win32() -> Any:
    try:
        import win32com.client  # type: ignore

        return win32com.client
    except ImportError as exc:  # pragma: no cover - Windows only
        raise ExporterError(
            "pywin32 is not installed. Run 'pip install pywin32' to write directly "
            "into Outlook, or use the .ics backend instead."
        ) from exc


class OutlookComExporter(Exporter):
    """Calendar ids are ``"<store id>|<folder entry id>"``.

    Folders are looked up again from those ids at export time, because COM
    objects must not be shared between the threads that list and write.
    """

    key = "outlook_com"
    name = "Outlook desktop (Windows)"
    hint = "Writes the appointment straight into the Outlook calendar you select."

    # ------------------------------------------------------------ plumbing
    def is_available(self) -> bool:
        if not sys.platform.startswith("win"):
            return False
        try:
            _import_win32()
        except ExporterError:
            return False
        return True

    def unavailable_reason(self) -> str:
        if not sys.platform.startswith("win"):
            return "Outlook COM is only available on Windows."
        return "pywin32 is not installed (pip install pywin32)."

    def _namespace(self) -> Any:
        win32com = _import_win32()
        try:
            app = win32com.Dispatch("Outlook.Application")
            return app.GetNamespace("MAPI")
        except Exception as exc:  # pragma: no cover - Windows only
            raise ExporterError(f"Could not connect to Outlook: {exc}") from exc

    @staticmethod
    def _calendar_id(folder: Any) -> str:
        store_id = ""
        try:
            store_id = folder.StoreID
        except Exception:  # pragma: no cover - Windows only
            pass
        return f"{store_id}|{folder.EntryID}"

    def _walk(self, folder: Any, account: str, found: list[Calendar], depth: int = 0) -> None:
        """Collect calendar folders, including sub-calendars, up to 3 levels deep."""
        try:
            is_calendar = folder.DefaultItemType == OL_APPOINTMENT_ITEM
        except Exception:  # pragma: no cover - Windows only
            is_calendar = False
        if is_calendar:
            found.append(Calendar(id=self._calendar_id(folder), name=folder.Name, account=account))
        if depth >= 3:
            return
        try:
            children = list(folder.Folders)
        except Exception:  # pragma: no cover - Windows only
            children = []
        for child in children:
            self._walk(child, account, found, depth + 1)

    # -------------------------------------------------------------- public
    def list_calendars(self) -> list[Calendar]:
        """Every calendar folder in every open mailbox, default first."""
        namespace = self._namespace()
        try:
            default = namespace.GetDefaultFolder(OL_FOLDER_CALENDAR)
            default_id = self._calendar_id(default)
            default_calendar = Calendar(id=default_id, name=default.Name,
                                        account="Default mailbox", is_default=True)
        except Exception as exc:  # pragma: no cover - Windows only
            raise ExporterError(f"Outlook has no default calendar available: {exc}") from exc

        found: list[Calendar] = []
        for store in namespace.Folders:
            try:
                self._walk(store, store.Name, found)
            except Exception:  # pragma: no cover - Windows only
                continue  # a mailbox that is offline or password-protected

        calendars, seen = [default_calendar], {default_id}
        for calendar in found:
            if calendar.id == default_id:
                # The walk knows which mailbox it came from; the default folder does not.
                default_calendar.account = calendar.account
                continue
            if calendar.id in seen:
                continue
            seen.add(calendar.id)
            calendars.append(calendar)
        return calendars

    def _resolve_folder(self, calendar: Calendar) -> Any:
        """Look the folder up again by id, on the thread that is about to use it."""
        store_id, _, entry_id = calendar.id.partition("|")
        namespace = self._namespace()
        try:
            if store_id:
                return namespace.GetFolderFromID(entry_id, store_id)
            return namespace.GetFolderFromID(entry_id)
        except Exception as exc:  # pragma: no cover - Windows only
            raise ExporterError(
                f"Calendar '{calendar.name}' is no longer available in Outlook ({exc}). "
                "Refresh the list and pick another one."
            ) from exc

    def export(self, entry: TimeEntry, calendar: Calendar, options: ExportOptions) -> ExportResult:
        folder = self._resolve_folder(calendar)
        try:
            appointment = folder.Items.Add(OL_APPOINTMENT_ITEM)
            appointment.Subject = options.subject
            appointment.Start = options.start.strftime("%Y-%m-%d %H:%M")
            appointment.End = options.end.strftime("%Y-%m-%d %H:%M")
            appointment.Body = options.body
            appointment.BusyStatus = BUSY_STATUS.get(options.show_as, 2)
            if options.categories:
                appointment.Categories = options.categories
            if options.private:
                appointment.Sensitivity = OL_SENSITIVITY_PRIVATE
            if options.reminder_minutes is None:
                appointment.ReminderSet = False
            else:
                appointment.ReminderSet = True
                appointment.ReminderMinutesBeforeStart = int(options.reminder_minutes)
            appointment.Save()
            reference = str(getattr(appointment, "EntryID", ""))
        except ExporterError:
            raise
        except Exception as exc:  # pragma: no cover - Windows only
            raise ExporterError(f"Outlook rejected the appointment: {exc}") from exc
        return ExportResult(
            ok=True,
            message=f"Saved to '{calendar.name}' in Outlook.",
            reference=reference,
            calendar_name=calendar.label,
        )

