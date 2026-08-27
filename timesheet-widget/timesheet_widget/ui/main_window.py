"""The widget itself: a small always-on-top window with a timer and entry list."""

from __future__ import annotations

import csv
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from .. import APP_NAME, __version__
from ..exporters import Calendar, ExportResult, build_exporters, pick_backend
from ..models import Task, TimeEntry
from ..storage import Store, csv_rows
from ..util import format_duration, format_hm, now_local, round_entry_times
from . import theme
from .dialogs import ManualEntryDialog, SettingsDialog, TasksDialog
from .export_dialog import ExportDialog, SignInNotice

MIN_ENTRY_SECONDS = 30


class TimesheetWidget(tk.Tk):
    def __init__(self, store: Optional[Store] = None) -> None:
        super().__init__()
        self.store = store or Store()
        self.title(APP_NAME)
        self.minsize(460, 560)
        self.fonts = theme.apply(self)
        self.exporters = build_exporters(self.store.settings, self._sign_in_started)

        self._tick_job: Optional[str] = None
        # The Graph backend starts a browser sign-in from a worker thread; Tk may
        # only be touched from this one, so the notice comes across a queue.
        self._sign_in_urls: "queue.Queue[str]" = queue.Queue()
        self._sign_in_notice: Optional[SignInNotice] = None
        self.clock_var = tk.StringVar(value="0:00:00")
        self.status_var = tk.StringVar(value="Ready")
        self.totals_var = tk.StringVar(value="")
        self.task_var = tk.StringVar()
        self.description_var = tk.StringVar()

        self._build()
        self._restore_geometry()
        self.apply_settings()
        self.refresh_tasks()
        self.refresh_entries()
        self._restore_running_timer()
        self._tick()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-n>", lambda _event: self.add_manual_entry())
        self.bind("<Control-Return>", lambda _event: self.toggle_timer())

    # -------------------------------------------------------------- layout
    def _build(self) -> None:
        root = ttk.Frame(self, padding=(14, 12))
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(4, weight=1)

        header = ttk.Frame(root)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=APP_NAME, style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(header, text="Tasks", style="Link.TButton", command=self.manage_tasks).grid(
            row=0, column=1, padx=(6, 0)
        )
        ttk.Button(header, text="Settings", style="Link.TButton", command=self.open_settings).grid(
            row=0, column=2, padx=(6, 0)
        )

        card = ttk.Frame(root, style="Card.TFrame", padding=14)
        card.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        card.columnconfigure(0, weight=1)

        ttk.Label(card, text="TASK", style="CardMuted.TLabel").grid(row=0, column=0, sticky="w")
        self.task_combo = ttk.Combobox(card, textvariable=self.task_var, width=30)
        self.task_combo.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 8))
        self.description_entry = ttk.Entry(card, textvariable=self.description_var)
        self.description_entry.grid(row=2, column=0, columnspan=2, sticky="ew")
        self._add_placeholder(self.description_entry, "Optional note for the calendar event")

        ttk.Label(card, textvariable=self.clock_var, style="Clock.TLabel").grid(
            row=3, column=0, sticky="w", pady=(10, 0)
        )
        self.timer_button = ttk.Button(card, text="Start", style="Go.TButton", width=10,
                                       command=self.toggle_timer)
        self.timer_button.grid(row=3, column=1, sticky="e", pady=(10, 0))
        self.discard_button = ttk.Button(card, text="Discard", command=self.discard_timer)
        self.discard_button.grid(row=4, column=1, sticky="e", pady=(6, 0))
        ttk.Label(card, textvariable=self.status_var, style="CardMuted.TLabel",
                  wraplength=260, justify="left").grid(row=4, column=0, sticky="w", pady=(6, 0))

        actions = ttk.Frame(root)
        actions.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(actions, text="+ Add entry manually", style="Accent.TButton",
                   command=self.add_manual_entry).pack(side="left")
        ttk.Button(actions, text="Export CSV", command=self.export_csv).pack(side="right")

        totals = ttk.Frame(root)
        totals.grid(row=3, column=0, sticky="ew", pady=(12, 4))
        ttk.Label(totals, textvariable=self.totals_var, style="Muted.TLabel").pack(side="left")
        ttk.Label(totals, text=f"v{__version__}", style="Muted.TLabel").pack(side="right")

        list_frame = ttk.Frame(root)
        list_frame.grid(row=4, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        columns = ("when", "task", "length", "calendar")
        self.tree = ttk.Treeview(list_frame, columns=columns, show="headings", selectmode="browse")
        headings = (("when", "When", 142), ("task", "Task", 142), ("length", "Time", 62),
                    ("calendar", "Outlook", 62))
        for key, title, width in headings:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w",
                             stretch=(key == "task"))
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.tag_configure("exported", foreground=theme.MUTED)
        self.tree.bind("<Double-1>", lambda _event: self.edit_selected())

        entry_actions = ttk.Frame(root)
        entry_actions.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(entry_actions, text="Send to Outlook", style="Accent.TButton",
                   command=self.export_selected).pack(side="left")
        ttk.Button(entry_actions, text="Edit", command=self.edit_selected).pack(side="left",
                                                                               padx=(8, 0))
        ttk.Button(entry_actions, text="Delete", command=self.delete_selected).pack(side="left",
                                                                                   padx=(8, 0))

    def _add_placeholder(self, entry: ttk.Entry, text: str) -> None:
        """Grey hint text that disappears on focus - keeps the card uncluttered."""
        entry.insert(0, text)
        entry.configure(foreground=theme.MUTED)
        entry._placeholder = text  # type: ignore[attr-defined]

        def on_focus_in(_event):
            if entry.get() == text:
                entry.delete(0, "end")
                entry.configure(foreground=theme.FG)

        def on_focus_out(_event):
            if not entry.get().strip():
                entry.insert(0, text)
                entry.configure(foreground=theme.MUTED)

        entry.bind("<FocusIn>", on_focus_in)
        entry.bind("<FocusOut>", on_focus_out)

    def _description(self) -> str:
        text = self.description_var.get().strip()
        placeholder = getattr(self.description_entry, "_placeholder", "")
        return "" if text == placeholder else text

    def _clear_description(self) -> None:
        self.description_entry.delete(0, "end")
        self.description_entry.configure(foreground=theme.MUTED)
        placeholder = getattr(self.description_entry, "_placeholder", "")
        if placeholder:
            self.description_entry.insert(0, placeholder)

    # ------------------------------------------------------------ settings
    def apply_settings(self) -> None:
        self.exporters = build_exporters(self.store.settings, self._sign_in_started)
        self.attributes("-topmost", bool(self.store.get("always_on_top")))

    def open_settings(self) -> None:
        SettingsDialog(self, self.store, on_change=self._settings_changed)

    def _settings_changed(self) -> None:
        self.apply_settings()
        self.refresh_entries()
        self.status_var.set("Settings saved")

    def manage_tasks(self) -> None:
        TasksDialog(self, self.store, on_change=self.refresh_tasks)

    def refresh_tasks(self) -> None:
        self.task_combo["values"] = [t.label for t in self.store.active_tasks()]

    # --------------------------------------------------------------- timer
    def _restore_running_timer(self) -> None:
        """Pick the timer back up if the widget was closed while it was running."""
        started = self.store.running_since()
        if started is None:
            return
        running = self.store.running or {}
        self.task_var.set(running.get("task_name", ""))
        description = running.get("description", "")
        if description:
            self.description_entry.delete(0, "end")
            self.description_entry.configure(foreground=theme.FG)
            self.description_entry.insert(0, description)
        self._set_running_ui(True)
        self.status_var.set(f"Running since {started:%H:%M}")

    def _set_running_ui(self, running: bool) -> None:
        self.timer_button.configure(text="Stop" if running else "Start",
                                    style="Stop.TButton" if running else "Go.TButton")
        self.discard_button.state(["!disabled"] if running else ["disabled"])
        self.task_combo.configure(state="disabled" if running else "normal")

    def toggle_timer(self) -> None:
        if self.store.running:
            self.stop_timer()
        else:
            self.start_timer()

    def _selected_task(self) -> Optional[Task]:
        text = self.task_var.get().strip()
        if not text:
            return None
        for task in self.store.tasks:
            if task.label.lower() == text.lower() or task.name.lower() == text.lower():
                return task
        return self.store.add_task(Task(name=text))

    def start_timer(self) -> None:
        task = self._selected_task()
        description = self._description()
        if task is None and not description:
            messagebox.showinfo(APP_NAME, "Pick a task (or type a new one) before starting.",
                                parent=self)
            self.task_combo.focus_set()
            return
        self.store.start_running(task, description)
        self.refresh_tasks()
        if task:
            self.task_var.set(task.label)
        self._set_running_ui(True)
        self.status_var.set(f"Running since {now_local():%H:%M}")
        self._tick()

    def stop_timer(self) -> None:
        started = self.store.running_since()
        running = dict(self.store.running or {})
        self.store.clear_running()
        self._set_running_ui(False)
        self.clock_var.set("0:00:00")
        if started is None:
            return
        end = now_local()
        if (end - started).total_seconds() < MIN_ENTRY_SECONDS:
            self.status_var.set("Timer stopped - too short to log")
            return
        start, end = round_entry_times(started, end, int(self.store.get("round_to_minutes", 15)))
        entry = TimeEntry(
            start=start,
            end=end,
            task_id=running.get("task_id", ""),
            task_name=running.get("task_name", "") or running.get("description", ""),
            description=running.get("description", ""),
        )
        self.store.add_entry(entry)
        self.refresh_entries()
        self.status_var.set(f"Logged {format_hm(entry.duration)}")
        self._clear_description()
        if self.store.get("prompt_export_after_stop"):
            self.open_export_dialog(entry)

    def discard_timer(self) -> None:
        if not self.store.running:
            return
        if messagebox.askyesno(APP_NAME, "Discard the running timer without logging it?",
                               parent=self):
            self.store.clear_running()
            self._set_running_ui(False)
            self.clock_var.set("0:00:00")
            self.status_var.set("Timer discarded")

    def _tick(self) -> None:
        """Update the clock once a second while the window is alive.

        Cancels any pending tick first, so calling it directly (as ``start_timer``
        does) never leaves two chains of callbacks running.
        """
        self._cancel_tick()
        try:
            if not self.winfo_exists():
                return
            self._drain_sign_in_notices()
            started = self.store.running_since()
            if started is not None:
                self.clock_var.set(format_duration(now_local() - started))
            self._tick_job = self.after(1000, self._tick)
        except tk.TclError:  # pragma: no cover - the window closed mid-tick
            return

    # ------------------------------------------------------------- entries
    def refresh_entries(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for entry in self.store.recent_entries(50):
            when = f"{entry.start:%a %d %b %H:%M}"
            calendar = "Sent" if entry.exported else "-"
            self.tree.insert(
                "", "end", iid=entry.id,
                values=(when, entry.task_name or entry.description, format_hm(entry.duration),
                        calendar),
                tags=("exported",) if entry.exported else (),
            )
        self.totals_var.set(
            f"Today {format_hm(self.store.today_total())}   |   "
            f"This week {format_hm(self.store.week_total())}"
        )

    def _selected_entry(self) -> Optional[TimeEntry]:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo(APP_NAME, "Select an entry in the list first.", parent=self)
            return None
        return self.store.entry_by_id(selection[0])

    def add_manual_entry(self) -> None:
        ManualEntryDialog(self, self.store, on_saved=self._entry_saved)

    def edit_selected(self) -> None:
        entry = self._selected_entry()
        if entry:
            ManualEntryDialog(self, self.store, on_saved=self._entry_saved, entry=entry)

    def delete_selected(self) -> None:
        entry = self._selected_entry()
        if entry and messagebox.askyesno(
            APP_NAME, f"Delete '{entry.subject}' ({format_hm(entry.duration)})?", parent=self
        ):
            self.store.remove_entry(entry.id)
            self.refresh_entries()
            self.status_var.set("Entry deleted")

    def _entry_saved(self, entry: TimeEntry, export: bool) -> None:
        self.refresh_entries()
        self.refresh_tasks()
        self.status_var.set(f"Saved {format_hm(entry.duration)}")
        if export:
            self.open_export_dialog(entry)

    # -------------------------------------------------------------- export
    def export_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        if entry.exported and not messagebox.askyesno(
            APP_NAME,
            f"This entry is already in '{entry.export_calendar}'. Send it again?",
            parent=self,
        ):
            return
        self.open_export_dialog(entry)

    def open_export_dialog(self, entry: TimeEntry) -> None:
        preferred_backend = pick_backend(self.exporters, self.store.get("export_backend")).key
        task = self.store.task_by_id(entry.task_id)
        preferred_calendar = (task.default_calendar if task and task.default_calendar
                              else self.store.get("last_calendar", ""))
        ExportDialog(
            self,
            entry=entry,
            exporters=self.exporters,
            preferred_backend=preferred_backend,
            preferred_calendar=preferred_calendar,
            on_exported=self._entry_exported,
            default_categories=task.categories if task else "",
        )

    def _entry_exported(self, entry: TimeEntry, result: ExportResult, backend_key: str,
                        calendar: Calendar) -> None:
        self.store.update_entry(entry)
        reference = f"{backend_key}:{calendar.id}"
        self.store.set("last_calendar", reference)
        task = self.store.task_by_id(entry.task_id)
        if task:
            task.default_calendar = reference
            self.store.update_task(task)
        self.refresh_entries()
        self.status_var.set(result.message)

    def _sign_in_started(self, url: str) -> None:
        """Called from the Graph worker thread; the UI thread picks it up.

        An empty URL means the sign-in has finished, so the notice can go.
        """
        self._sign_in_urls.put(url)

    def _drain_sign_in_notices(self) -> None:
        while True:
            try:
                url = self._sign_in_urls.get_nowait()
            except queue.Empty:
                break
            self._close_sign_in_notice()
            if url:
                self._sign_in_notice = SignInNotice(self, url)

    def _close_sign_in_notice(self) -> None:
        """The sign-in finished (or failed), so the notice has done its job."""
        notice, self._sign_in_notice = self._sign_in_notice, None
        if notice is not None:
            try:
                notice.destroy()
            except tk.TclError:  # pragma: no cover - already closed by the user
                pass

    def export_csv(self) -> None:
        if not self.store.entries:
            messagebox.showinfo(APP_NAME, "There are no entries to export yet.", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export timesheet",
            defaultextension=".csv",
            initialfile=f"timesheet-{now_local():%Y-%m-%d}.csv",
            filetypes=[("CSV file", "*.csv")],
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            csv.writer(handle).writerows(csv_rows(self.store.entries))
        self.status_var.set(f"Exported {len(self.store.entries)} entries to CSV")

    # ------------------------------------------------------------- window
    def _restore_geometry(self) -> None:
        geometry = self.store.get("window_geometry", "")
        if geometry:
            try:
                self.geometry(geometry)
                return
            except tk.TclError:  # pragma: no cover - invalid stored geometry
                pass
        self.geometry("470x640")

    def _cancel_tick(self) -> None:
        if self._tick_job is not None:
            try:
                self.after_cancel(self._tick_job)
            except tk.TclError:  # pragma: no cover - already gone
                pass
            self._tick_job = None

    def destroy(self) -> None:
        """Cancel the pending clock tick so Tk does not complain on shutdown."""
        self._cancel_tick()
        super().destroy()

    def _on_close(self) -> None:
        try:
            self.store.set("window_geometry", self.geometry())
        except tk.TclError:  # pragma: no cover
            pass
        if self.store.running and not messagebox.askyesno(
            APP_NAME, "The timer is still running. It will keep running when you reopen the "
                      "widget.\n\nClose anyway?", parent=self
        ):
            return
        self.destroy()
