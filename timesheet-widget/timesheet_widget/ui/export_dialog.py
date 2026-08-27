"""The 'Send to Outlook' dialog: review the event, then choose its calendar."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from datetime import timedelta
from tkinter import messagebox, ttk
from typing import Callable, Optional

from ..exporters import Calendar, Exporter, ExporterError, ExportOptions, ExportResult
from ..models import TimeEntry
from ..util import combine, format_hm, now_local
from . import theme
from .async_task import run_async

SHOW_AS_CHOICES = [("Busy", "busy"), ("Free", "free"), ("Tentative", "tentative"), ("Out of office", "oof")]
REMINDER_CHOICES = [("No reminder", None), ("At start", 0), ("5 minutes before", 5),
                    ("15 minutes before", 15), ("1 hour before", 60)]


class ExportDialog(tk.Toplevel):
    """Modal dialog. Calls ``on_exported(entry, result, backend_key, calendar)`` on success."""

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
        super().__init__(master)
        self.entry = entry
        self.exporters = exporters
        self.on_exported = on_exported
        self.calendars: list[Calendar] = []
        self.busy = False

        self.title("Send to Outlook")
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(master)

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

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _event: self._close())
        self.update_idletasks()
        self._centre_on(master)
        self.grab_set()
        self.subject_entry.focus_set()

    # ------------------------------------------------------------- layout
    def _build(self) -> None:
        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="Calendar event", style="Heading.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )

        ttk.Label(outer, text="Subject").grid(row=1, column=0, sticky="w", pady=(12, 2))
        self.subject_entry = ttk.Entry(outer, textvariable=self.subject_var, width=44)
        self.subject_entry.grid(row=2, column=0, columnspan=3, sticky="ew")

        ttk.Label(outer, text="Date").grid(row=3, column=0, sticky="w", pady=(10, 2))
        ttk.Label(outer, text="Start").grid(row=3, column=1, sticky="w", pady=(10, 2))
        ttk.Label(outer, text="End").grid(row=3, column=2, sticky="w", pady=(10, 2))
        date_entry = ttk.Entry(outer, textvariable=self.date_var, width=14)
        date_entry.grid(row=4, column=0, sticky="ew", padx=(0, 8))
        start_entry = ttk.Entry(outer, textvariable=self.start_var, width=8)
        start_entry.grid(row=4, column=1, sticky="ew", padx=(0, 8))
        end_entry = ttk.Entry(outer, textvariable=self.end_var, width=8)
        end_entry.grid(row=4, column=2, sticky="ew")
        for widget in (date_entry, start_entry, end_entry):
            widget.bind("<KeyRelease>", lambda _event: self._refresh_duration())

        ttk.Label(outer, textvariable=self.duration_var, style="Muted.TLabel").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(4, 0)
        )

        ttk.Label(outer, text="Notes on the appointment").grid(row=6, column=0, columnspan=3,
                                                               sticky="w", pady=(10, 2))
        self.body_text = tk.Text(
            outer, height=4, width=44, bg=theme.CARD_ALT, fg=theme.FG, insertbackground=theme.FG,
            relief="flat", highlightthickness=1, highlightbackground=theme.BORDER, wrap="word",
            padx=6, pady=6, font=theme.body_font(),
        )
        self.body_text.grid(row=7, column=0, columnspan=3, sticky="ew")
        self.body_text.insert("1.0", self._default_body())

        ttk.Separator(outer, orient="horizontal").grid(row=8, column=0, columnspan=3,
                                                       sticky="ew", pady=14)

        ttk.Label(outer, text="Send to", style="Heading.TLabel").grid(row=9, column=0,
                                                                     columnspan=3, sticky="w")
        ttk.Label(outer, text="Outlook connection").grid(row=10, column=0, columnspan=3,
                                                        sticky="w", pady=(10, 2))
        self.backend_combo = ttk.Combobox(outer, textvariable=self.backend_var, state="readonly",
                                          values=[], width=42)
        self.backend_combo.grid(row=11, column=0, columnspan=3, sticky="ew")
        self.backend_combo.bind("<<ComboboxSelected>>", lambda _event: self._backend_changed())

        ttk.Label(outer, text="Calendar").grid(row=12, column=0, columnspan=3, sticky="w",
                                               pady=(10, 2))
        calendar_row = ttk.Frame(outer)
        calendar_row.grid(row=13, column=0, columnspan=3, sticky="ew")
        calendar_row.columnconfigure(0, weight=1)
        self.calendar_combo = ttk.Combobox(calendar_row, textvariable=self.calendar_var,
                                           state="readonly", values=[], width=36)
        self.calendar_combo.grid(row=0, column=0, sticky="ew")
        self.refresh_button = ttk.Button(calendar_row, text="Refresh", width=8,
                                         command=self._load_calendars)
        self.refresh_button.grid(row=0, column=1, padx=(8, 0))

        self.hint_label = ttk.Label(outer, text="", style="Muted.TLabel", wraplength=380,
                                    justify="left")
        self.hint_label.grid(row=14, column=0, columnspan=3, sticky="w", pady=(6, 0))

        options = ttk.Frame(outer)
        options.grid(row=15, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        ttk.Label(options, text="Show as").grid(row=0, column=0, sticky="w")
        ttk.Combobox(options, textvariable=self.show_as_var, state="readonly", width=14,
                     values=[label for label, _ in SHOW_AS_CHOICES]).grid(row=1, column=0,
                                                                         sticky="w", padx=(0, 10))
        ttk.Label(options, text="Reminder").grid(row=0, column=1, sticky="w")
        ttk.Combobox(options, textvariable=self.reminder_var, state="readonly", width=18,
                     values=[label for label, _ in REMINDER_CHOICES]).grid(row=1, column=1,
                                                                          sticky="w", padx=(0, 10))
        ttk.Label(options, text="Categories").grid(row=0, column=2, sticky="w")
        ttk.Entry(options, textvariable=self.categories_var, width=16).grid(row=1, column=2,
                                                                           sticky="ew")
        ttk.Checkbutton(outer, text="Mark as private", variable=self.private_var).grid(
            row=16, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )

        self.status_label = ttk.Label(outer, textvariable=self.status_var, style="Muted.TLabel",
                                      wraplength=380, justify="left")
        self.status_label.grid(row=17, column=0, columnspan=3, sticky="w", pady=(10, 0))

        buttons = ttk.Frame(outer)
        buttons.grid(row=18, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self._close).pack(side="left", padx=(0, 8))
        self.export_button = ttk.Button(buttons, text="Add to calendar", style="Accent.TButton",
                                        command=self._export)
        self.export_button.pack(side="left")

        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=0)
        outer.columnconfigure(2, weight=0)

    def _default_body(self) -> str:
        lines = [f"Logged with Timesheet Widget - {format_hm(self.entry.duration)}"]
        if self.entry.description and self.entry.description != self.entry.task_name:
            lines.append(self.entry.description)
        if self.entry.notes:
            lines.append("")
            lines.append(self.entry.notes)
        return "\n".join(lines)

    def _centre_on(self, master) -> None:
        try:
            x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
            y = master.winfo_rooty() + 40
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except tk.TclError:  # pragma: no cover - depends on window manager
            pass

    # ------------------------------------------------------------ backends
    def _backend_labels(self) -> dict[str, str]:
        labels = {}
        for key, exporter in self.exporters.items():
            suffix = "" if exporter.is_available() else "  - not set up"
            labels[f"{exporter.name}{suffix}"] = key
        return labels

    def _select_initial_backend(self, preferred_backend: str, preferred_calendar: str) -> None:
        self._labels = self._backend_labels()
        self.backend_combo["values"] = list(self._labels)
        self._pending_calendar_id = ""
        if preferred_calendar and ":" in preferred_calendar:
            backend_key, _, calendar_id = preferred_calendar.partition(":")
            self._pending_calendar_id = calendar_id
            if backend_key in self.exporters:
                preferred_backend = backend_key
        for label, key in self._labels.items():
            if key == preferred_backend:
                self.backend_var.set(label)
                break
        else:
            self.backend_var.set(next(iter(self._labels)))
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
            self.calendar_combo["values"] = []
            self.calendar_var.set("")
            self.status_var.set(exporter.unavailable_reason())
            return
        self.status_var.set("")
        self._load_calendars()

    def _load_calendars(self) -> None:
        exporter = self.exporter
        if not exporter.is_available():
            return
        self._set_busy(True, "Loading your calendars...")
        run_async(
            self,
            exporter.list_calendars,
            on_success=self._calendars_loaded,
            on_error=self._calendars_failed,
        )

    def _calendars_loaded(self, calendars: list[Calendar]) -> None:
        self.calendars = calendars
        self.calendar_combo["values"] = [c.label for c in calendars]
        chosen = None
        if self._pending_calendar_id:
            chosen = next((c for c in calendars if c.id == self._pending_calendar_id), None)
        if chosen is None:
            chosen = next((c for c in calendars if c.is_default), calendars[0] if calendars else None)
        self.calendar_var.set(chosen.label if chosen else "")
        self._set_busy(False, "" if calendars else "No calendars found for this connection.")

    def _calendars_failed(self, error: Exception) -> None:
        self.calendars = []
        self.calendar_combo["values"] = []
        self.calendar_var.set("")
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
        self.duration_var.set(f"Duration {format_hm(end - start)}")

    def _times(self):
        from ..util import parse_date_input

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
        subject = self.subject_var.get().strip() or "Time entry"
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
        self._set_busy(True, f"Adding to '{calendar.name}'...")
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
        # Keep the time edits made in the dialog on the stored entry.
        self.entry.start, self.entry.end = options.start, options.end
        self.entry.exported_at = now_local()
        self.entry.export_backend = self.backend_key
        self.entry.export_calendar = calendar.label
        self.entry.export_ref = result.reference
        self.on_exported(self.entry, result, self.backend_key, calendar)
        self.after(400, self._close)

    def _export_failed(self, error: Exception) -> None:
        self._set_busy(False, str(error))
        if isinstance(error, ExporterError):
            messagebox.showerror("Could not reach Outlook", str(error), parent=self)
        else:
            messagebox.showerror("Export failed", f"{type(error).__name__}: {error}", parent=self)

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:  # pragma: no cover
            pass
        self.destroy()


class DeviceCodePrompt(tk.Toplevel):
    """Shown while the Graph backend waits for the user to finish signing in."""

    def __init__(self, master, url: str, code: str) -> None:
        super().__init__(master)
        self.title("Sign in to Microsoft")
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(master)
        frame = ttk.Frame(self, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Finish signing in", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(
            frame,
            text=f"Open {url} and enter this code:",
            style="Muted.TLabel",
            wraplength=320,
            justify="left",
        ).pack(anchor="w", pady=(8, 6))
        code_entry = ttk.Entry(frame, width=18, justify="center")
        code_entry.insert(0, code)
        code_entry.configure(state="readonly")
        code_entry.pack(anchor="w", pady=(0, 10))
        row = ttk.Frame(frame)
        row.pack(anchor="w")
        ttk.Button(row, text="Open sign-in page", style="Accent.TButton",
                   command=lambda: webbrowser.open(url)).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Copy code", command=lambda: self._copy(code)).pack(side="left",
                                                                                padx=(0, 8))
        ttk.Button(row, text="Close", command=self.destroy).pack(side="left")

    def _copy(self, code: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(code)
