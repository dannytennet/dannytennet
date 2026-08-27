"""The 'Send to Outlook' sheet: review the event, then choose its calendar."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from datetime import timedelta
from tkinter import messagebox
from typing import Callable, Optional

from ..exporters import Calendar, Exporter, ExporterError, ExportOptions, ExportResult
from ..models import TimeEntry
from ..util import combine, format_hm, now_local, parse_date_input
from . import theme
from .async_task import run_async
from .dialogs import Sheet, field_label
from .widgets import Card, PillButton, Select, Separator, Switch, TextField

SHOW_AS_CHOICES = [("Busy", "busy"), ("Free", "free"), ("Tentative", "tentative"),
                   ("Out of office", "oof")]
REMINDER_CHOICES = [("No reminder", None), ("At start", 0), ("5 minutes before", 5),
                    ("15 minutes before", 15), ("1 hour before", 60)]


class ExportDialog(Sheet):
    """Modal sheet. Calls ``on_exported(entry, result, backend_key, calendar)``."""

    def __init__(
        self,
        master,
        entry: TimeEntry,
        exporters: dict[str, Exporter],
        preferred_backend: str,
        preferred_calendar: str,
        on_exported: Callable[[TimeEntry, ExportResult, str, Calendar], None],
        default_categories: str = "",
    ) -> None:
        super().__init__(master, "Send to Outlook")
        self.entry = entry
        self.exporters = exporters
        self.on_exported = on_exported
        self.calendars: list[Calendar] = []
        self.busy = False

        self.backend_var = tk.StringVar()
        self.calendar_var = tk.StringVar()
        self.subject_var = tk.StringVar(value=entry.subject)
        self.date_var = tk.StringVar(value=entry.start.strftime("%Y-%m-%d"))
        self.start_var = tk.StringVar(value=entry.start.strftime("%H:%M"))
        self.end_var = tk.StringVar(value=entry.end.strftime("%H:%M"))
        self.categories_var = tk.StringVar(value=default_categories)
        self.show_as_var = tk.StringVar(value="Busy")
        self.reminder_var = tk.StringVar(value="No reminder")
        self.private_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="")
        self.duration_var = tk.StringVar(value=format_hm(entry.duration))

        self._build()
        self._select_initial_backend(preferred_backend, preferred_calendar)
        self.show(master)
        self.subject_field.focus_set()

    # ------------------------------------------------------------- layout
    def _build(self) -> None:
        surface = self.palette.surface

        event_card = Card(self.content, padding=theme.SPACE_L)
        event_card.pack(fill="x")
        event_card.stretch_body()
        body = event_card.body

        field_label(body, "SUBJECT", surface)
        self.subject_field = TextField(body, textvariable=self.subject_var, background=surface,
                                       width=34)
        self.subject_field.pack(fill="x")

        times = tk.Frame(body, bg=surface)
        times.pack(fill="x", pady=(theme.SPACE_M, 0))
        for index, (label, var, width) in enumerate(
            (("DATE", self.date_var, 12), ("FROM", self.start_var, 8), ("TO", self.end_var, 8))
        ):
            column = tk.Frame(times, bg=surface)
            column.pack(side="left", fill="x", expand=index == 0, padx=(0, 8))
            field_label(column, label, surface)
            field = TextField(column, textvariable=var, background=surface, width=width)
            field.pack(fill="x")
            field.bind_keys("<KeyRelease>", lambda _e: self._refresh_duration())

        tk.Label(body, textvariable=self.duration_var, font=theme.font("caption"), bg=surface,
                 fg=self.palette.text_secondary).pack(anchor="w", pady=(theme.SPACE_S, 0))

        field_label(body, "NOTES ON THE APPOINTMENT", surface, pady=(theme.SPACE_M, 4))
        self.body_text = tk.Text(
            body, height=3, width=40, bg=self.palette.fill, fg=self.palette.text,
            insertbackground=self.palette.text, relief="flat", highlightthickness=0, wrap="word",
            padx=10, pady=8, font=theme.font("body"),
        )
        self.body_text.pack(fill="x")
        self.body_text.insert("1.0", self._default_body())

        calendar_card = Card(self.content, padding=theme.SPACE_L)
        calendar_card.pack(fill="x", pady=(theme.SPACE_M, 0))
        calendar_card.stretch_body()
        body = calendar_card.body

        field_label(body, "OUTLOOK CONNECTION", surface)
        self.backend_select = Select(body, variable=self.backend_var, background=surface,
                                     command=lambda _v: self._backend_changed())
        self.backend_select.pack(fill="x")

        field_label(body, "CALENDAR", surface, pady=(theme.SPACE_M, 4))
        calendar_row = tk.Frame(body, bg=surface)
        calendar_row.pack(fill="x")
        self.calendar_select = Select(calendar_row, variable=self.calendar_var, background=surface)
        self.calendar_select.pack(side="left", fill="x", expand=True)
        self.refresh_button = PillButton(calendar_row, text="Refresh", height=34,
                                         command=self._load_calendars, background=surface)
        self.refresh_button.pack(side="left", padx=(6, 0))

        self.hint_label = tk.Label(body, text="", font=theme.font("caption"), bg=surface,
                                   fg=self.palette.text_tertiary, wraplength=330, justify="left")
        self.hint_label.pack(anchor="w", pady=(6, 0))

        Separator(body, background=surface).pack(fill="x", pady=theme.SPACE_M)

        options = tk.Frame(body, bg=surface)
        options.pack(fill="x")
        for index, (label, var, values) in enumerate((
            ("SHOW AS", self.show_as_var, [l for l, _ in SHOW_AS_CHOICES]),
            ("REMINDER", self.reminder_var, [l for l, _ in REMINDER_CHOICES]),
        )):
            column = tk.Frame(options, bg=surface)
            column.pack(side="left", fill="x", expand=True, padx=(0, 8 if index == 0 else 0))
            field_label(column, label, surface)
            Select(column, values=values, variable=var, background=surface, width=150).pack(
                fill="x")

        field_label(body, "OUTLOOK CATEGORIES", surface, pady=(theme.SPACE_M, 4))
        TextField(body, textvariable=self.categories_var, background=surface,
                  placeholder="Comma-separated, e.g. Finance").pack(fill="x")

        private_row = tk.Frame(body, bg=surface)
        private_row.pack(fill="x", pady=(theme.SPACE_M, 0))
        tk.Label(private_row, text="Mark as private", font=theme.font("body"), bg=surface,
                 fg=self.palette.text).pack(side="left")
        Switch(private_row, variable=self.private_var, background=surface).pack(side="right")

        self.status_label = tk.Label(self.content, textvariable=self.status_var,
                                     font=theme.font("caption"), bg=self.palette.canvas,
                                     fg=self.palette.text_secondary, wraplength=340,
                                     justify="left")
        self.status_label.pack(anchor="w", pady=(theme.SPACE_M, 0))

        self.export_button = PillButton(self.footer, text="Add to calendar", variant="primary",
                                        height=34, command=self._export)
        self.export_button.pack(side="right")
        PillButton(self.footer, text="Cancel", variant="plain", height=34,
                   command=self.close).pack(side="right", padx=(0, theme.SPACE_S))

    def _default_body(self) -> str:
        lines = [f"Logged with Timesheet Widget - {format_hm(self.entry.duration)}"]
        if self.entry.description and self.entry.description != self.entry.task_name:
            lines.append(self.entry.description)
        if self.entry.notes:
            lines.append("")
            lines.append(self.entry.notes)
        return "\n".join(lines)

    # ------------------------------------------------------------ backends
    def _backend_labels(self) -> dict[str, str]:
        labels = {}
        for key, exporter in self.exporters.items():
            suffix = "" if exporter.is_available() else "  · not set up"
            labels[f"{exporter.name}{suffix}"] = key
        return labels

    def _select_initial_backend(self, preferred_backend: str, preferred_calendar: str) -> None:
        self._labels = self._backend_labels()
        self._pending_calendar_id = ""
        if preferred_calendar and ":" in preferred_calendar:
            backend_key, _, calendar_id = preferred_calendar.partition(":")
            self._pending_calendar_id = calendar_id
            if backend_key in self.exporters:
                preferred_backend = backend_key
        chosen = next((label for label, key in self._labels.items() if key == preferred_backend),
                      next(iter(self._labels)))
        self.backend_var.set(chosen)
        self.backend_select.set_values(list(self._labels))
        self.backend_var.set(chosen)
        self._backend_changed()

    @property
    def backend_key(self) -> str:
        return self._labels.get(self.backend_var.get(), "ics")

    @property
    def exporter(self) -> Exporter:
        return self.exporters[self.backend_key]

    def _backend_changed(self) -> None:
        exporter = self.exporter
        self.hint_label.configure(text=exporter.hint)
        if not exporter.is_available():
            self.calendars = []
            self.calendar_select.set_values([])
            self.status_var.set(exporter.unavailable_reason())
            return
        self.status_var.set("")
        self._load_calendars()

    def _load_calendars(self) -> None:
        exporter = self.exporter
        if not exporter.is_available():
            return
        self._set_busy(True, "Loading your calendars…")
        run_async(
            self,
            exporter.list_calendars,
            on_success=self._calendars_loaded,
            on_error=self._calendars_failed,
        )

    def _calendars_loaded(self, calendars: list[Calendar]) -> None:
        self.calendars = calendars
        self.calendar_select.set_values([c.label for c in calendars])
        chosen = None
        if self._pending_calendar_id:
            chosen = next((c for c in calendars if c.id == self._pending_calendar_id), None)
        if chosen is None:
            chosen = next((c for c in calendars if c.is_default), calendars[0] if calendars else None)
        self.calendar_var.set(chosen.label if chosen else "")
        self._set_busy(False, "" if calendars else "No calendars found for this connection.")

    def _calendars_failed(self, error: Exception) -> None:
        self.calendars = []
        self.calendar_select.set_values([])
        self._set_busy(False, str(error))

    def _set_busy(self, busy: bool, status: str) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.export_button.configure(state=state)
        self.refresh_button.configure(state=state)
        self.status_var.set(status)

    # -------------------------------------------------------------- export
    def _selected_calendar(self) -> Optional[Calendar]:
        label = self.calendar_var.get()
        return next((c for c in self.calendars if c.label == label), None)

    def _refresh_duration(self) -> None:
        try:
            start, end = self._times()
        except ValueError as exc:
            self.duration_var.set(str(exc))
            return
        self.duration_var.set(f"{format_hm(end - start)} in the calendar")

    def _times(self):
        date = parse_date_input(self.date_var.get())
        start = combine(date, self.start_var.get())
        end = combine(date, self.end_var.get())
        if end <= start:
            # An entry that runs past midnight ends on the following day.
            end += timedelta(days=1)
        return start, end

    def _export_options(self) -> ExportOptions:
        start, end = self._times()
        show_as = dict(SHOW_AS_CHOICES).get(self.show_as_var.get(), "busy")
        reminder = dict(REMINDER_CHOICES).get(self.reminder_var.get())
        subject = self.subject_field.get().strip() or "Time entry"
        return ExportOptions(
            subject=subject,
            start=start,
            end=end,
            body=self.body_text.get("1.0", "end").strip(),
            categories=self.categories_var.get().strip(),
            reminder_minutes=reminder,
            show_as=show_as,
            private=self.private_var.get(),
        )

    def _export(self) -> None:
        if self.busy:
            return
        calendar = self._selected_calendar()
        if calendar is None:
            messagebox.showwarning("Pick a calendar",
                                   "Choose which calendar this entry should go to.", parent=self)
            return
        try:
            options = self._export_options()
        except ValueError as exc:
            messagebox.showwarning("Check the times", str(exc), parent=self)
            return
        self._set_busy(True, f"Adding to '{calendar.name}'…")
        exporter = self.exporter
        run_async(
            self,
            lambda: exporter.export(self.entry, calendar, options),
            on_success=lambda result: self._export_done(result, calendar, options),
            on_error=self._export_failed,
        )

    def _export_done(self, result: ExportResult, calendar: Calendar, options: ExportOptions) -> None:
        self._set_busy(False, result.message)
        if not result.ok:
            messagebox.showerror("Export failed", result.message, parent=self)
            return
        # Keep the time edits made in the sheet on the stored entry.
        self.entry.start, self.entry.end = options.start, options.end
        self.entry.exported_at = now_local()
        self.entry.export_backend = self.backend_key
        self.entry.export_calendar = calendar.label
        self.entry.export_ref = result.reference
        self.on_exported(self.entry, result, self.backend_key, calendar)
        self.after(400, self.close)

    def _export_failed(self, error: Exception) -> None:
        self._set_busy(False, str(error))
        if isinstance(error, ExporterError):
            messagebox.showerror("Could not reach Outlook", str(error), parent=self)
        else:
            messagebox.showerror("Export failed", f"{type(error).__name__}: {error}", parent=self)

    # Kept for the tests and callers that used the old dialog API.
    def _close(self) -> None:
        self.close()


class SignInNotice(Sheet):
    """Shown while the browser is away at the Microsoft sign-in page."""

    def __init__(self, master, url: str) -> None:
        super().__init__(
            master, "Finish signing in",
            "Your browser has opened the Microsoft sign-in page. This window closes itself "
            "once you are done.",
        )
        card = Card(self.content, padding=theme.SPACE_L)
        card.pack(fill="x")
        card.stretch_body()
        tk.Label(card.body, text="If no browser opened, use the link below.",
                 font=theme.font("caption"), bg=self.palette.surface,
                 fg=self.palette.text_secondary, wraplength=300, justify="left").pack(anchor="w")
        row = tk.Frame(card.body, bg=self.palette.surface)
        row.pack(fill="x", pady=(theme.SPACE_M, 0))
        PillButton(row, text="Open sign-in page", variant="primary", height=32,
                   command=lambda: webbrowser.open(url),
                   background=self.palette.surface).pack(side="left")
        PillButton(row, text="Copy link", height=32, command=lambda: self._copy(url),
                   background=self.palette.surface).pack(side="left", padx=(theme.SPACE_S, 0))
        PillButton(self.footer, text="Close", variant="plain", height=32,
                   command=self.close).pack(side="right")
        self.show(master)

    def _copy(self, url: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(url)
