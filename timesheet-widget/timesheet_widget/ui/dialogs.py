"""Sheets: manual entry, task management and settings."""

from __future__ import annotations

import csv
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox
from typing import Callable, Optional

from ..models import Task, TimeEntry
from ..storage import Store, csv_rows
from ..util import (
    combine,
    format_hm,
    now_local,
    parse_date_input,
    parse_duration_input,
    preset_range,
)
from . import theme
from .widgets import (Card, PillButton, Select, Separator, Switch, TaskDropdown,
                      TextField, ellipsize)


class Sheet(tk.Toplevel):
    """A modal panel: title, content, and a footer of actions."""

    def __init__(self, master, title: str, subtitle: str = "") -> None:
        super().__init__(master)
        self.palette = theme.palette
        self.title(title)
        self.configure(bg=self.palette.canvas)
        self.resizable(False, False)
        self.transient(master)
        self.bind("<Escape>", lambda _event: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.container = tk.Frame(self, bg=self.palette.canvas)
        self.container.pack(fill="both", expand=True, padx=theme.SPACE_L, pady=theme.SPACE_L)

        heading = tk.Frame(self.container, bg=self.palette.canvas)
        heading.pack(fill="x", pady=(0, theme.SPACE_M))
        tk.Label(heading, text=title, font=theme.font("title"), bg=self.palette.canvas,
                 fg=self.palette.text).pack(anchor="w")
        if subtitle:
            tk.Label(heading, text=subtitle, font=theme.font("caption"), bg=self.palette.canvas,
                     fg=self.palette.text_secondary, justify="left").pack(anchor="w", pady=(3, 0))

        self.content = tk.Frame(self.container, bg=self.palette.canvas)
        self.content.pack(fill="both", expand=True)
        self.footer = tk.Frame(self.container, bg=self.palette.canvas)
        self.footer.pack(fill="x", pady=(theme.SPACE_L, 0))

    def show(self, master) -> None:
        self.update_idletasks()
        try:
            x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
            y = master.winfo_rooty() + 48
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except tk.TclError:  # pragma: no cover - window manager dependent
            pass
        self.grab_set()

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:  # pragma: no cover
            pass
        self.destroy()


def field_label(parent, text: str, background: str, pady: tuple[int, int] = (0, 4)) -> tk.Label:
    label = tk.Label(parent, text=text, font=theme.font("caption"), bg=background,
                     fg=theme.palette.text_secondary)
    label.pack(anchor="w", pady=pady)
    return label


class ManualEntryDialog(Sheet):
    """Type a timesheet entry by hand (or edit one you already logged)."""

    def __init__(
        self,
        master,
        store: Store,
        on_saved: Callable[[TimeEntry, bool], None],
        entry: Optional[TimeEntry] = None,
    ) -> None:
        super().__init__(master, "Edit entry" if entry else "Add entry")
        self.store = store
        self.on_saved = on_saved
        self.entry = entry

        reference = entry.start if entry else now_local()
        default_start = entry.start if entry else (now_local() - timedelta(hours=1))
        default_end = entry.end if entry else now_local()

        self.task_var = tk.StringVar(value=self._initial_task_label())
        self.description_var = tk.StringVar(value=entry.description if entry else "")
        self.date_var = tk.StringVar(value=reference.strftime("%Y-%m-%d"))
        self.start_var = tk.StringVar(value=default_start.strftime("%H:%M"))
        self.end_var = tk.StringVar(value=default_end.strftime("%H:%M"))
        self.duration_var = tk.StringVar(value="")
        self.summary_var = tk.StringVar(value="")

        self._build()
        if entry:
            self.notes_text.insert("1.0", entry.notes)
        self._recalculate()
        self.show(master)

    def _initial_task_label(self) -> str:
        if not self.entry:
            return ""
        task = self.store.task_by_id(self.entry.task_id)
        return task.label if task else self.entry.task_name

    def _build(self) -> None:
        card = Card(self.content, padding=theme.SPACE_L)
        card.pack(fill="x")
        body = card.body
        surface = self.palette.surface

        field_label(body, "TASK", surface)
        picker = tk.Frame(body, bg=surface)
        picker.pack(fill="x")
        self.task_field = TextField(picker, textvariable=self.task_var, background=surface,
                                    width=28, placeholder="Pick a task or type a new one")
        self.task_field.pack(side="left", fill="x", expand=True)
        tasks = [t.label for t in self.store.active_tasks()]
        if tasks:
            PillButton(picker, text="▾", command=self._show_task_menu, height=34, width=38,
                       background=surface).pack(side="left", padx=(6, 0))

        field_label(body, "WHAT DID YOU DO? (OPTIONAL)", surface, pady=(theme.SPACE_M, 4))
        TextField(body, textvariable=self.description_var, background=surface,
                  placeholder="Shown as the calendar subject").pack(fill="x")

        times = tk.Frame(body, bg=surface)
        times.pack(fill="x", pady=(theme.SPACE_M, 0))
        for index, (label, var, width) in enumerate(
            (("DATE", self.date_var, 12), ("FROM", self.start_var, 8),
             ("TO", self.end_var, 8), ("OR LENGTH", self.duration_var, 9))
        ):
            column = tk.Frame(times, bg=surface)
            column.pack(side="left", fill="x", expand=index == 0, padx=(0, 8))
            field_label(column, label, surface)
            field = TextField(column, textvariable=var, background=surface, width=width)
            field.pack(fill="x")
            if var is self.duration_var:
                field.bind_keys("<KeyRelease>", lambda _e: self._duration_changed())
            else:
                field.bind_keys("<KeyRelease>", lambda _e: self._recalculate())

        tk.Label(body, textvariable=self.summary_var, font=theme.font("caption"), bg=surface,
                 fg=self.palette.text_secondary).pack(anchor="w", pady=(theme.SPACE_S, 0))

        field_label(body, "NOTES", surface, pady=(theme.SPACE_M, 4))
        self.notes_text = tk.Text(
            body, height=3, width=40, bg=self.palette.fill, fg=self.palette.text,
            insertbackground=self.palette.text, relief="flat", highlightthickness=0, wrap="word",
            padx=10, pady=8, font=theme.font("body"),
        )
        self.notes_text.pack(fill="x")

        PillButton(self.footer, text="Save & send to Outlook", variant="primary", height=34,
                   command=lambda: self._save(True)).pack(side="right")
        PillButton(self.footer, text="Save", height=34,
                   command=lambda: self._save(False)).pack(side="right", padx=(0, theme.SPACE_S))
        PillButton(self.footer, text="Cancel", variant="plain", height=34,
                   command=self.close).pack(side="left")

    def _show_task_menu(self) -> None:
        field = self.task_field
        TaskDropdown(
            self, self.store.active_tasks(), self.task_field.set,
            x=field.winfo_rootx(), y=field.winfo_rooty() + field.winfo_height() + 4,
            width=field.winfo_width() + 44,
            regrab=self,   # this sheet is modal; take the grab back afterwards
        )

    # ------------------------------------------------------------- helpers
    def _duration_changed(self) -> None:
        """Typing a length moves the end time relative to the start."""
        text = self.duration_var.get().strip()
        if not text:
            self._recalculate()
            return
        try:
            date = parse_date_input(self.date_var.get())
            start = combine(date, self.start_var.get())
            length = parse_duration_input(text)
        except ValueError as exc:
            self.summary_var.set(str(exc))
            return
        end = start + length
        self.end_var.set(end.strftime("%H:%M"))
        self.summary_var.set(f"{start:%H:%M} – {end:%H:%M}  ·  {format_hm(length)}")

    def _recalculate(self) -> None:
        try:
            start, end = self._times()
        except ValueError as exc:
            self.summary_var.set(str(exc))
            return
        self.summary_var.set(f"{start:%a %d %b}  ·  {start:%H:%M} – {end:%H:%M}  ·  "
                             f"{format_hm(end - start)}")

    def _times(self):
        date = parse_date_input(self.date_var.get())
        start = combine(date, self.start_var.get())
        end = combine(date, self.end_var.get())
        if end <= start:
            end += timedelta(days=1)
        return start, end

    def _resolve_task(self) -> tuple[str, str]:
        """Match the typed text to a task, creating one if it is new."""
        text = self.task_field.get().strip()
        if not text:
            return "", ""
        for task in self.store.tasks:
            if task.label.lower() == text.lower() or task.name.lower() == text.lower():
                return task.id, task.label
        task = self.store.add_task(Task(name=text))
        return task.id, task.label

    def _save(self, export: bool) -> None:
        try:
            start, end = self._times()
        except ValueError as exc:
            messagebox.showwarning("Check the times", str(exc), parent=self)
            return
        description = self.description_var.get().strip()
        task_id, task_name = self._resolve_task()
        if not task_name and not description:
            messagebox.showwarning("Add a task", "Pick a task or describe what you did.",
                                   parent=self)
            return
        notes = self.notes_text.get("1.0", "end").strip()
        if self.entry is None:
            entry = TimeEntry(
                start=start, end=end, task_id=task_id,
                task_name=task_name or description, description=description, notes=notes,
            )
            self.store.add_entry(entry)
        else:
            entry = self.entry
            entry.start, entry.end = start, end
            entry.task_id, entry.task_name = task_id, task_name or description
            entry.description, entry.notes = description, notes
            self.store.update_entry(entry)
        self.close()
        self.on_saved(entry, export)


class TasksDialog(Sheet):
    """Add, rename and remove the tasks behind the timer's picker."""

    def __init__(self, master, store: Store, on_change: Callable[[], None]) -> None:
        super().__init__(master, "Tasks", "Saved tasks appear in the timer's picker.")
        self.store = store
        self.on_change = on_change
        self.selected_id: Optional[str] = None

        self.name_var = tk.StringVar()
        self.project_var = tk.StringVar()
        self.categories_var = tk.StringVar()

        list_card = Card(self.content, padding=0)
        list_card.pack(fill="x")
        list_card.stretch_body()
        self.list_canvas = tk.Canvas(list_card.body, height=190, highlightthickness=0, bd=0,
                                     bg=self.palette.surface)
        self.list_canvas.pack(fill="both", expand=True, pady=theme.SPACE_S)
        self.list_canvas.bind("<Button-1>", self._on_click)
        self.list_canvas.bind("<Configure>", lambda _e: self._reload())
        self.list_canvas.bind("<MouseWheel>",
                              lambda e: self.list_canvas.yview_scroll(-1 if e.delta > 0 else 1,
                                                                      "units"))
        self.list_canvas.bind("<Button-4>", lambda _e: self.list_canvas.yview_scroll(-3, "units"))
        self.list_canvas.bind("<Button-5>", lambda _e: self.list_canvas.yview_scroll(3, "units"))

        form = Card(self.content, padding=theme.SPACE_L)
        form.pack(fill="x", pady=(theme.SPACE_M, 0))
        form.stretch_body()
        surface = self.palette.surface
        row = tk.Frame(form.body, bg=surface)
        row.pack(fill="x")
        for label, var, expand in (("TASK NAME", self.name_var, True),
                                   ("PROJECT", self.project_var, False),
                                   ("OUTLOOK CATEGORIES", self.categories_var, False)):
            column = tk.Frame(row, bg=surface)
            column.pack(side="left", fill="x", expand=expand, padx=(0, 8))
            field_label(column, label, surface)
            TextField(column, textvariable=var, background=surface,
                      width=16 if not expand else 18).pack(fill="x")

        buttons = tk.Frame(form.body, bg=surface)
        buttons.pack(fill="x", pady=(theme.SPACE_M, 0))
        self.save_button = PillButton(buttons, text="Add task", variant="primary", height=32,
                                      command=self._add_or_update, background=surface)
        self.save_button.pack(side="left")
        PillButton(buttons, text="Clear", variant="plain", height=32, command=self._clear,
                   background=surface).pack(side="left", padx=(theme.SPACE_S, 0))
        self.remove_button = PillButton(buttons, text="Remove", height=32, command=self._remove,
                                        background=surface)
        self.remove_button.pack(side="right")
        self.remove_button.configure(state="disabled")

        PillButton(self.footer, text="Done", variant="primary", height=34,
                   command=self.close).pack(side="right")
        PillButton(self.footer, text="Add BOQ items", height=34,
                   command=self._add_boq).pack(side="left")
        self._reload()
        self.show(master)

    # ---------------------------------------------------------------- list
    def _reload(self) -> None:
        canvas = self.list_canvas
        canvas.delete("all")
        width = canvas.winfo_width()
        if width <= 1:
            return
        tasks = self.store.active_tasks()
        if not tasks:
            canvas.create_text(width / 2, 40, text="No tasks yet", font=theme.font("body"),
                               fill=self.palette.text_tertiary)
            return
        for index, task in enumerate(tasks):
            top = index * 38
            if task.id == self.selected_id:
                canvas.create_rectangle(0, top, width, top + 38, fill=self.palette.accent_soft,
                                        outline="")
            elif index:
                canvas.create_line(16, top, width - 16, top, fill=self.palette.separator)
            canvas.create_text(16, top + 19, anchor="w",
                               text=ellipsize(task.name, theme.font("body"), width * 0.45),
                               font=theme.font("body"), fill=self.palette.text)
            detail = " · ".join(part for part in (task.project, task.categories) if part)
            canvas.create_text(width - 16, top + 19, anchor="e",
                               text=ellipsize(detail, theme.font("caption"), width * 0.45),
                               font=theme.font("caption"), fill=self.palette.text_secondary)
        canvas.configure(scrollregion=(0, 0, width, len(tasks) * 38))

    def _on_click(self, event) -> None:
        tasks = self.store.active_tasks()
        index = int(self.list_canvas.canvasy(event.y) // 38)
        if 0 <= index < len(tasks):
            task = tasks[index]
            self.selected_id = task.id
            self.name_var.set(task.name)
            self.project_var.set(task.project)
            self.categories_var.set(task.categories)
            self.save_button.configure(text="Save changes")
            self.remove_button.configure(state="normal")
        else:
            self._clear()
        self._reload()

    def _clear(self) -> None:
        self.selected_id = None
        self.name_var.set("")
        self.project_var.set("")
        self.categories_var.set("")
        self.save_button.configure(text="Add task")
        self.remove_button.configure(state="disabled")
        self._reload()

    def _add_or_update(self) -> None:
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("Name needed", "Give the task a name.", parent=self)
            return
        if self.selected_id:
            task = self.store.task_by_id(self.selected_id)
            if task:
                task.name = name
                task.project = self.project_var.get().strip()
                task.categories = self.categories_var.get().strip()
                self.store.update_task(task)
        else:
            self.store.add_task(
                Task(name=name, project=self.project_var.get().strip(),
                     categories=self.categories_var.get().strip())
            )
        self._clear()
        self.on_change()

    def _remove(self) -> None:
        task = self.store.task_by_id(self.selected_id or "")
        if task and messagebox.askyesno("Remove task", f"Remove '{task.label}'?", parent=self):
            self.store.remove_task(task.id)
            self._clear()
            self.on_change()

    def _add_boq(self) -> None:
        """Bring in any Bill of Quantities claim items that are missing."""
        added = self.store.add_missing_boq_tasks()
        self._reload()
        self.on_change()
        message = (f"Added {added} claim item{'s' if added != 1 else ''}."
                   if added else "Every claim item is already in the list.")
        messagebox.showinfo("BOQ task list", message, parent=self)


class ExportCsvDialog(Sheet):
    """Pick a date range, see what it covers, save those entries as CSV."""

    PRESETS = ["This week", "Last week", "This month", "Last month", "Today",
               "All entries", "Custom range"]

    def __init__(self, master, store: Store,
                 on_done: Callable[[int, str], None]) -> None:
        super().__init__(master, "Export CSV",
                         "Entries whose day falls inside the range are included.")
        self.store = store
        self.on_done = on_done

        self.preset_var = tk.StringVar(value="This month")
        self.from_var = tk.StringVar()
        self.to_var = tk.StringVar()
        self.summary_var = tk.StringVar()

        card = Card(self.content, padding=theme.SPACE_L)
        card.pack(fill="x")
        card.stretch_body()
        body = card.body
        surface = self.palette.surface

        field_label(body, "RANGE", surface)
        self.preset_select = Select(body, values=self.PRESETS, variable=self.preset_var,
                                    background=surface, command=lambda _v: self._preset_changed())
        self.preset_select.pack(fill="x")

        dates = tk.Frame(body, bg=surface)
        dates.pack(fill="x", pady=(theme.SPACE_M, 0))
        for index, (label, var) in enumerate((("FROM", self.from_var), ("TO", self.to_var))):
            column = tk.Frame(dates, bg=surface)
            column.pack(side="left", fill="x", expand=True, padx=(0, 8 if index == 0 else 0))
            field_label(column, label, surface)
            field = TextField(column, textvariable=var, background=surface, width=12)
            field.pack(fill="x")
            field.bind_keys("<KeyRelease>", lambda _e: self._dates_edited())

        tk.Label(body, textvariable=self.summary_var, font=theme.font("caption"), bg=surface,
                 fg=self.palette.text_secondary).pack(anchor="w", pady=(theme.SPACE_S, 0))

        self.save_button = PillButton(self.footer, text="Save CSV…", variant="primary",
                                      height=34, command=self._save)
        self.save_button.pack(side="right")
        PillButton(self.footer, text="Cancel", variant="plain", height=34,
                   command=self.close).pack(side="right", padx=(0, theme.SPACE_S))

        self._preset_changed()
        self.show(master)

    # ------------------------------------------------------------- the range
    def _preset_changed(self) -> None:
        name = self.preset_var.get()
        bounds = preset_range(name)
        if bounds is None and name == "All entries" and self.store.entries:
            starts = [e.start for e in self.store.entries]
            bounds = (min(starts), max(starts))
        if bounds is not None:
            self.from_var.set(bounds[0].strftime("%Y-%m-%d"))
            self.to_var.set(bounds[1].strftime("%Y-%m-%d"))
        self._refresh_summary()

    def _dates_edited(self) -> None:
        """Typing a date means the presets no longer describe the range."""
        if self.preset_var.get() != "Custom range":
            self.preset_var.set("Custom range")
        self._refresh_summary()

    def _range(self) -> tuple[datetime, datetime]:
        start = parse_date_input(self.from_var.get())
        end = parse_date_input(self.to_var.get())
        if end < start:
            raise ValueError("The To date is before the From date.")
        return start, end

    def _entries(self) -> list[TimeEntry]:
        start, end = self._range()
        return self.store.entries_between(start, end + timedelta(days=1))

    def _refresh_summary(self) -> None:
        try:
            entries = self._entries()
        except ValueError as exc:
            self.summary_var.set(str(exc))
            return
        total = sum((e.duration for e in entries), timedelta())
        count = len(entries)
        noun = "entry" if count == 1 else "entries"
        self.summary_var.set(f"{count} {noun}  ·  {format_hm(total)}")

    # ----------------------------------------------------------------- save
    def _save(self) -> None:
        try:
            start, end = self._range()
            entries = self._entries()
        except ValueError as exc:
            messagebox.showwarning("Check the dates", str(exc), parent=self)
            return
        if not entries:
            messagebox.showinfo("Nothing to export",
                                "There are no entries in that range.", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export timesheet",
            defaultextension=".csv",
            initialfile=f"timesheet-{start:%Y-%m-%d}-to-{end:%Y-%m-%d}.csv",
            filetypes=[("CSV file", "*.csv")],
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            csv.writer(handle).writerows(csv_rows(entries))
        self.close()
        self.on_done(len(entries), path)


class SettingsDialog(Sheet):
    """Grouped settings: where entries go, how they are rounded, how it looks."""

    BACKENDS = [("Choose automatically", "auto"),
                ("Outlook desktop (Windows)", "outlook_com"),
                ("Microsoft 365 (online)", "graph"),
                ("Calendar file (.ics)", "ics")]
    ROUNDING = [("Exact minutes", 1), ("5 minutes", 5), ("6 minutes (0.1h)", 6),
                ("10 minutes", 10), ("15 minutes", 15), ("30 minutes", 30)]
    APPEARANCE = [("Match system", "system"), ("Light", "light"), ("Dark", "dark")]

    def __init__(self, master, store: Store, on_change: Callable[..., None]) -> None:
        super().__init__(master, "Settings")
        self.store = store
        self.on_change = on_change
        self._appearance_before = store.get("appearance", "system")

        self.backend_var = tk.StringVar(value=self._label(self.BACKENDS,
                                                          store.get("export_backend")))
        self.rounding_var = tk.StringVar(value=self._label(self.ROUNDING,
                                                           store.get("round_to_minutes")))
        self.appearance_var = tk.StringVar(value=self._label(self.APPEARANCE,
                                                             store.get("appearance", "system")))
        self.prompt_var = tk.BooleanVar(value=bool(store.get("prompt_export_after_stop")))
        self.open_ics_var = tk.BooleanVar(value=bool(store.get("open_ics_after_export")))
        self.on_top_var = tk.BooleanVar(value=bool(store.get("always_on_top")))
        self.client_id_var = tk.StringVar(value=store.get("graph_client_id", ""))
        self.tenant_var = tk.StringVar(value=store.get("graph_tenant", "common"))

        self._build()
        self.show(master)

    @staticmethod
    def _label(pairs, value) -> str:
        return next((label for label, item in pairs if item == value), pairs[0][0])

    def _build(self) -> None:
        surface = self.palette.surface

        calendar_card = Card(self.content, padding=theme.SPACE_L)
        calendar_card.pack(fill="x")
        calendar_card.stretch_body()
        body = calendar_card.body
        field_label(body, "SEND ENTRIES TO", surface)
        Select(body, values=[label for label, _ in self.BACKENDS], variable=self.backend_var,
               background=surface).pack(fill="x")
        tk.Label(body, text=("Automatic prefers Outlook desktop, then Microsoft 365, then a "
                             "calendar file."),
                 font=theme.font("caption"), bg=surface, fg=self.palette.text_tertiary,
                 wraplength=330, justify="left").pack(anchor="w", pady=(6, 0))

        field_label(body, "ROUND ENTRY TIMES TO", surface, pady=(theme.SPACE_M, 4))
        Select(body, values=[label for label, _ in self.ROUNDING], variable=self.rounding_var,
               background=surface).pack(fill="x")

        Separator(body, background=surface).pack(fill="x", pady=theme.SPACE_M)
        self._switch_row(body, "Ask to send to Outlook when I stop the timer", self.prompt_var)
        self._switch_row(body, "Open the calendar file after saving it", self.open_ics_var)
        self._switch_row(body, "Keep the widget on top of other windows", self.on_top_var)

        appearance_card = Card(self.content, padding=theme.SPACE_L)
        appearance_card.pack(fill="x", pady=(theme.SPACE_M, 0))
        appearance_card.stretch_body()
        field_label(appearance_card.body, "APPEARANCE", surface)
        Select(appearance_card.body, values=[label for label, _ in self.APPEARANCE],
               variable=self.appearance_var, background=surface).pack(fill="x")

        account_card = Card(self.content, padding=theme.SPACE_L)
        account_card.pack(fill="x", pady=(theme.SPACE_M, 0))
        account_card.stretch_body()
        body = account_card.body
        field_label(body, "MICROSOFT 365 SIGN-IN", surface)
        tk.Label(body, text=("Only needed for the online connection. You sign in through your "
                             "browser the first time you export; no password is stored."),
                 font=theme.font("caption"), bg=surface, fg=self.palette.text_tertiary,
                 wraplength=330, justify="left").pack(anchor="w")
        field_label(body, "APPLICATION (CLIENT) ID", surface, pady=(theme.SPACE_M, 4))
        TextField(body, textvariable=self.client_id_var, background=surface).pack(fill="x")
        field_label(body, "TENANT", surface, pady=(theme.SPACE_M, 4))
        TextField(body, textvariable=self.tenant_var, background=surface).pack(fill="x")
        PillButton(body, text="Sign out of Microsoft 365", height=30, command=self._sign_out,
                   background=surface).pack(anchor="w", pady=(theme.SPACE_M, 0))

        PillButton(self.footer, text="Save", variant="primary", height=34,
                   command=self._save).pack(side="right")
        PillButton(self.footer, text="Cancel", variant="plain", height=34,
                   command=self.close).pack(side="right", padx=(0, theme.SPACE_S))

    def _switch_row(self, parent, text: str, variable: tk.BooleanVar) -> None:
        row = tk.Frame(parent, bg=self.palette.surface)
        row.pack(fill="x", pady=5)
        tk.Label(row, text=text, font=theme.font("body"), bg=self.palette.surface,
                 fg=self.palette.text, anchor="w", wraplength=250, justify="left").pack(side="left")
        Switch(row, variable=variable, background=self.palette.surface).pack(side="right")

    def _sign_out(self) -> None:
        from ..exporters.graph import TokenCache

        TokenCache().clear()
        messagebox.showinfo("Signed out", "You will be asked to sign in on the next export.",
                            parent=self)

    def _save(self) -> None:
        appearance = dict(self.APPEARANCE)[self.appearance_var.get()]
        self.store.update_settings(
            {
                "export_backend": dict(self.BACKENDS)[self.backend_var.get()],
                "round_to_minutes": dict(self.ROUNDING)[self.rounding_var.get()],
                "appearance": appearance,
                "prompt_export_after_stop": self.prompt_var.get(),
                "open_ics_after_export": self.open_ics_var.get(),
                "always_on_top": self.on_top_var.get(),
                "graph_client_id": self.client_id_var.get().strip(),
                "graph_tenant": self.tenant_var.get().strip() or "common",
            }
        )
        self.close()
        self.on_change(appearance != self._appearance_before)
