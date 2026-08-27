"""The widget: a compact window with a timer card and the day's entries."""

from __future__ import annotations

import csv
import queue
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional

from .. import APP_NAME, __version__
from ..exporters import Calendar, ExportResult, build_exporters, pick_backend
from ..models import Task, TimeEntry
from ..storage import Store, csv_rows
from ..util import format_duration, format_hm, now_local, round_entry_times
from . import theme
from .dialogs import ManualEntryDialog, SettingsDialog, TasksDialog
from .compact_bar import BAR_HEIGHT, BAR_WIDTH, CompactBar
from .entry_list import EntryList
from .export_dialog import ExportDialog, SignInNotice
from .widgets import Card, IconButton, PillButton, TextField, VectorIcon

MIN_ENTRY_SECONDS = 30


class TimesheetWidget(tk.Tk):
    def __init__(self, store: Optional[Store] = None) -> None:
        super().__init__()
        self.store = store or Store()
        self.title(APP_NAME)
        self.minsize(400, 560)
        self.palette = theme.use(self, self.store.get("appearance", "system"))
        self.exporters = build_exporters(self.store.settings, self._sign_in_started)

        self._tick_job: Optional[str] = None
        # The Graph backend starts a browser sign-in from a worker thread; Tk may
        # only be touched from this one, so the notice comes across a queue.
        self._sign_in_urls: "queue.Queue[str]" = queue.Queue()
        self._sign_in_notice: Optional[SignInNotice] = None
        self.compact_bar: Optional[CompactBar] = None

        self.clock_var = tk.StringVar(value="0:00:00")
        self.status_var = tk.StringVar(value="Ready when you are")
        self.totals_var = tk.StringVar(value="")
        self.task_var = tk.StringVar()

        self._build()
        self._restore_geometry()
        self.apply_settings()
        self.refresh_tasks()
        self.refresh_entries()
        self._restore_running_timer()
        if self.store.get("compact_mode"):
            self.enter_compact()
        self._tick()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-n>", lambda _event: self.add_manual_entry())
        self.bind("<Control-Return>", lambda _event: self.toggle_timer())
        self.bind("<Control-m>", lambda _event: self.toggle_compact())

    # -------------------------------------------------------------- layout
    def _build(self) -> None:
        palette = self.palette
        self.root_frame = tk.Frame(self, bg=palette.canvas)
        self.root_frame.pack(fill="both", expand=True, padx=theme.SPACE_L,
                             pady=(theme.SPACE_M, theme.SPACE_L))

        self._build_header(self.root_frame)
        self._build_timer_card(self.root_frame)
        self._build_entries(self.root_frame)
        self._build_footer(self.root_frame)

    def _build_header(self, parent) -> None:
        header = tk.Frame(parent, bg=self.palette.canvas)
        header.pack(fill="x", pady=(0, theme.SPACE_M))
        tk.Label(header, text=APP_NAME, font=theme.font("title"), bg=self.palette.canvas,
                 fg=self.palette.text).pack(side="left")
        IconButton(header, "⚙", command=self.open_settings).pack(side="right")
        self.menu_button = IconButton(header, "•••", command=self._show_overflow_menu)
        self.menu_button.pack(side="right", padx=(0, 2))
        VectorIcon(header, "compact", command=self.enter_compact,
                   background=self.palette.canvas).pack(side="right", padx=(0, 2))

    def _build_timer_card(self, parent) -> None:
        card = Card(parent, padding=theme.SPACE_L)
        card.pack(fill="x")
        card.stretch_body()
        body = card.body
        surface = self.palette.surface

        tk.Label(body, text="CURRENT TASK", font=theme.font("caption_bold"), bg=surface,
                 fg=self.palette.text_tertiary).pack(anchor="w")

        picker = tk.Frame(body, bg=surface)
        picker.pack(fill="x", pady=(6, theme.SPACE_M))
        self.task_field = TextField(picker, textvariable=self.task_var, background=surface,
                                    placeholder="What are you working on?")
        self.task_field.pack(side="left", fill="x", expand=True)
        self.task_menu_button = IconButton(picker, "▾", command=self._show_task_menu,
                                           background=surface)
        self.task_menu_button.pack(side="left", padx=(6, 0))

        clock_row = tk.Frame(body, bg=surface)
        clock_row.pack(fill="x")
        self.clock_label = tk.Label(clock_row, textvariable=self.clock_var,
                                    font=theme.font("timer"), bg=surface, fg=self.palette.text)
        self.clock_label.pack(side="left")
        self.timer_button = PillButton(clock_row, text="Start", command=self.toggle_timer,
                                       variant="primary", height=40, radius=20, width=104,
                                       background=surface)
        self.timer_button.pack(side="right", pady=(6, 0))

        status_row = tk.Frame(body, bg=surface)
        status_row.pack(fill="x", pady=(theme.SPACE_S, 0))
        self.status_label = tk.Label(status_row, textvariable=self.status_var,
                                     font=theme.font("caption"), bg=surface,
                                     fg=self.palette.text_secondary, anchor="w",
                                     justify="left", wraplength=240)
        self.status_label.pack(side="left")
        self.discard_button = PillButton(status_row, text="Discard", command=self.discard_timer,
                                         variant="plain", height=26, background=surface)
        self.discard_button.pack(side="right")

    def _build_entries(self, parent) -> None:
        totals = tk.Frame(parent, bg=self.palette.canvas)
        totals.pack(fill="x", pady=(theme.SPACE_L, theme.SPACE_S))
        tk.Label(totals, textvariable=self.totals_var, font=theme.font("caption"),
                 bg=self.palette.canvas, fg=self.palette.text_secondary).pack(side="left")
        PillButton(totals, text="+ Add entry", command=self.add_manual_entry, variant="secondary",
                   height=28, background=self.palette.canvas).pack(side="right")

        card = Card(parent, padding=0, background=self.palette.surface)
        card.pack(fill="both", expand=True)
        card.stretch_body()
        self.entry_list = EntryList(
            card.body, on_select=lambda _id: self._update_entry_actions(),
            on_activate=lambda entry_id: self.edit_entry(entry_id),
            background=self.palette.surface, height=220,
        )
        self.entry_list.pack(fill="both", expand=True, pady=theme.SPACE_S)

    def _build_footer(self, parent) -> None:
        footer = tk.Frame(parent, bg=self.palette.canvas)
        footer.pack(fill="x", pady=(theme.SPACE_M, 0))
        self.export_button = PillButton(footer, text="Send to Outlook", command=self.export_selected,
                                        variant="primary", height=34,
                                        background=self.palette.canvas)
        self.export_button.pack(side="left")
        self.edit_button = PillButton(footer, text="Edit", command=self.edit_selected, height=34,
                                      background=self.palette.canvas)
        self.edit_button.pack(side="left", padx=(theme.SPACE_S, 0))
        self.delete_button = PillButton(footer, text="Delete", command=self.delete_selected,
                                        height=34, background=self.palette.canvas)
        self.delete_button.pack(side="left", padx=(theme.SPACE_S, 0))
        self._update_entry_actions()

    def _update_entry_actions(self) -> None:
        state = "normal" if self.entry_list.selected_id else "disabled"
        for button in (self.export_button, self.edit_button, self.delete_button):
            button.configure(state=state)

    # ---------------------------------------------------------------- tasks
    def refresh_tasks(self) -> None:
        self._task_labels = [t.label for t in self.store.active_tasks()]

    def _show_task_menu(self) -> None:
        """The chevron lists saved tasks; the field itself accepts new ones."""
        menu = tk.Menu(self, tearoff=0)
        for label in self._task_labels:
            menu.add_command(label=label, command=lambda value=label: self._pick_task(value))
        if not self._task_labels:
            menu.add_command(label="No saved tasks yet", state="disabled")
        menu.add_separator()
        menu.add_command(label="Manage tasks…", command=self.manage_tasks)
        try:
            widget = self.task_menu_button
            menu.tk_popup(widget.winfo_rootx() - 180, widget.winfo_rooty() + widget.winfo_height())
        finally:
            menu.grab_release()

    def _pick_task(self, label: str) -> None:
        self.task_field.set(label)

    def _task_text(self) -> str:
        return self.task_field.get().strip()

    def _selected_task(self) -> Optional[Task]:
        text = self._task_text()
        if not text:
            return None
        for task in self.store.tasks:
            if task.label.lower() == text.lower() or task.name.lower() == text.lower():
                return task
        return self.store.add_task(Task(name=text))

    def manage_tasks(self) -> None:
        TasksDialog(self, self.store, on_change=self.refresh_tasks)

    def _show_overflow_menu(self) -> None:
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Manage tasks…", command=self.manage_tasks)
        menu.add_command(label="Export timesheet as CSV…", command=self.export_csv)
        menu.add_separator()
        menu.add_command(label=f"{APP_NAME} {__version__}", state="disabled")
        try:
            widget = self.menu_button
            menu.tk_popup(widget.winfo_rootx() - 150,
                          widget.winfo_rooty() + widget.winfo_height() + 4)
        finally:
            menu.grab_release()

    # ------------------------------------------------------------ settings
    def apply_settings(self) -> None:
        self.exporters = build_exporters(self.store.settings, self._sign_in_started)
        self.attributes("-topmost", bool(self.store.get("always_on_top")))

    def open_settings(self) -> None:
        SettingsDialog(self, self.store, on_change=self._settings_changed)

    def _settings_changed(self, appearance_changed: bool = False) -> None:
        self.apply_settings()
        if appearance_changed:
            self.restyle()
        self.refresh_entries()
        self.status_var.set("Settings saved")

    def restyle(self) -> None:
        """Rebuild the UI after an appearance change - colours are baked in."""
        self.palette = theme.use(self, self.store.get("appearance", "system"))
        self.root_frame.destroy()
        self._build()
        self.refresh_tasks()
        self.refresh_entries()
        if self.store.running:
            self._restore_running_timer()

    # -------------------------------------------------------- compact mode
    @property
    def compact_mode(self) -> bool:
        return self.compact_bar is not None

    def toggle_compact(self) -> None:
        if self.compact_mode:
            self.exit_compact()
        else:
            self.enter_compact()

    def enter_compact(self) -> None:
        """Shrink to the taskbar-height strip."""
        if self.compact_mode:
            return
        self.store.set("window_geometry", self.geometry())
        self.root_frame.pack_forget()
        self.compact_bar = CompactBar(
            self,
            clock_var=self.clock_var,
            on_toggle_timer=self.toggle_timer,
            on_expand=self.exit_compact,
            on_pin_change=self._set_compact_pinned,
            on_moved=self._compact_moved,
            pinned=bool(self.store.get("compact_pinned", True)),
        )
        self.compact_bar.pack(fill="both", expand=True)
        self.compact_bar.set_state(self.store.running is not None, self._task_text())
        self.minsize(BAR_WIDTH, BAR_HEIGHT)
        self._apply_frameless(True)
        self.geometry(self._compact_geometry())
        self.attributes("-topmost", bool(self.store.get("compact_pinned", True)))
        self.store.set("compact_mode", True)

    def exit_compact(self) -> None:
        """Bring the full window back."""
        if not self.compact_mode:
            return
        self.store.set("compact_geometry", f"+{self.winfo_x()}+{self.winfo_y()}")
        self.compact_bar.destroy()
        self.compact_bar = None
        self.root_frame.pack(fill="both", expand=True, padx=theme.SPACE_L,
                             pady=(theme.SPACE_M, theme.SPACE_L))
        self.minsize(400, 560)
        self._apply_frameless(False)
        self._restore_geometry()
        self.attributes("-topmost", bool(self.store.get("always_on_top")))
        self.store.set("compact_mode", False)

    def _apply_frameless(self, frameless: bool) -> None:
        """Toggle the window border; re-map so the change actually takes."""
        self.withdraw()
        self.overrideredirect(frameless)
        self.deiconify()
        self.lift()

    def _compact_geometry(self) -> str:
        stored = self.store.get("compact_geometry", "")
        if stored:
            return f"{BAR_WIDTH}x{BAR_HEIGHT}{stored}"
        x = max(0, self.winfo_screenwidth() - BAR_WIDTH - 16)
        return f"{BAR_WIDTH}x{BAR_HEIGHT}+{x}+12"

    def _compact_moved(self) -> None:
        if self.compact_mode:
            self.store.set("compact_geometry", f"+{self.winfo_x()}+{self.winfo_y()}")

    def _set_compact_pinned(self, pinned: bool) -> None:
        self.store.set("compact_pinned", pinned)
        self.attributes("-topmost", pinned)

    # --------------------------------------------------------------- timer
    def _restore_running_timer(self) -> None:
        """Pick the timer back up if the widget was closed while it was running."""
        started = self.store.running_since()
        if started is None:
            return
        running = self.store.running or {}
        self.task_field.set(running.get("task_name", ""))
        self._set_running_ui(True)
        self.status_var.set(f"Running since {started:%H:%M}")

    def _set_running_ui(self, running: bool) -> None:
        self.timer_button.configure(text="Stop" if running else "Start",
                                    variant="danger" if running else "primary")
        self.discard_button.configure(state="normal" if running else "disabled")
        self.task_field.set_enabled(not running)
        self.task_menu_button.set_enabled(not running)
        if self.compact_bar is not None:
            self.compact_bar.set_state(running, self._task_text())

    def toggle_timer(self) -> None:
        if self.store.running:
            self.stop_timer()
        else:
            self.start_timer()

    def start_timer(self) -> None:
        task = self._selected_task()
        if task is None:
            # No task to time yet - the mini bar has no picker, so open up.
            if self.compact_mode:
                self.exit_compact()
            messagebox.showinfo(APP_NAME, "Type what you are working on, or pick a saved task.",
                                parent=self)
            self.task_field.focus_set()
            return
        self.store.start_running(task, "")
        self.refresh_tasks()
        self.task_field.set(task.label)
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
        self.entry_list.select(entry.id)
        self.status_var.set(f"Logged {format_hm(entry.duration)}")
        if self.store.get("prompt_export_after_stop"):
            # Reviewing the event needs the full window, not the mini bar.
            if self.compact_mode:
                self.exit_compact()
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
        entries = self.store.recent_entries(50)
        self.entry_list.set_entries(entries)
        if self.entry_list.selected_id is None and entries:
            self.entry_list.selected_id = entries[0].id
            self.entry_list.redraw()
        self.totals_var.set(
            f"Today {format_hm(self.store.today_total())}  ·  "
            f"This week {format_hm(self.store.week_total())}"
        )
        self._update_entry_actions()

    def _selected_entry(self) -> Optional[TimeEntry]:
        entry = self.entry_list.selected_entry()
        if entry is None:
            messagebox.showinfo(APP_NAME, "Select an entry in the list first.", parent=self)
        return entry

    def add_manual_entry(self) -> None:
        ManualEntryDialog(self, self.store, on_saved=self._entry_saved)

    def edit_entry(self, entry_id: str) -> None:
        entry = self.store.entry_by_id(entry_id)
        if entry:
            ManualEntryDialog(self, self.store, on_saved=self._entry_saved, entry=entry)

    def edit_selected(self) -> None:
        entry = self._selected_entry()
        if entry:
            self.edit_entry(entry.id)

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
        self.entry_list.select(entry.id)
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
        self._close_sign_in_notice()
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
        self.geometry("420x640")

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
            if self.compact_mode:
                self.store.set("compact_geometry", f"+{self.winfo_x()}+{self.winfo_y()}")
            else:
                self.store.set("window_geometry", self.geometry())
        except tk.TclError:  # pragma: no cover
            pass
        if self.store.running and not messagebox.askyesno(
            APP_NAME, "The timer is still running. It will keep running when you reopen the "
                      "widget.\n\nClose anyway?", parent=self
        ):
            return
        self.destroy()
