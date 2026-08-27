"""Manual entry, task management and settings dialogs."""

from __future__ import annotations

import tkinter as tk
from datetime import timedelta
from tkinter import messagebox, ttk
from typing import Callable, Optional

from ..models import Task, TimeEntry
from ..storage import Store
from ..util import (
    combine,
    format_hm,
    now_local,
    parse_date_input,
    parse_duration_input,
)
from . import theme


class ModalDialog(tk.Toplevel):
    """Shared plumbing: dark background, modal grab, escape to close, centring."""

    def __init__(self, master, title: str) -> None:
        super().__init__(master)
        self.title(title)
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(master)
        self.bind("<Escape>", lambda _event: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def show(self, master) -> None:
        self.update_idletasks()
        try:
            x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
            y = master.winfo_rooty() + 40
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


class ManualEntryDialog(ModalDialog):
    """Type a timesheet entry by hand (or edit one you already logged)."""

    def __init__(
        self,
        master,
        store: Store,
        on_saved: Callable[[TimeEntry, bool], None],
        entry: Optional[TimeEntry] = None,
    ) -> None:
        super().__init__(master, "Edit entry" if entry else "Add timesheet entry")
        self.store = store
        self.on_saved = on_saved
        self.entry = entry

        reference = entry.start if entry else now_local()
        default_end = entry.end if entry else now_local()
        default_start = entry.start if entry else (now_local() - timedelta(hours=1))

        self.task_var = tk.StringVar()
        self.description_var = tk.StringVar(value=entry.description if entry else "")
        self.date_var = tk.StringVar(value=reference.strftime("%Y-%m-%d"))
        self.start_var = tk.StringVar(value=default_start.strftime("%H:%M"))
        self.end_var = tk.StringVar(value=default_end.strftime("%H:%M"))
        self.duration_var = tk.StringVar(value="")
        self.summary_var = tk.StringVar(value="")

        self._build()
        self._task_choices()
        if entry and entry.task_id:
            task = store.task_by_id(entry.task_id)
            if task:
                self.task_var.set(task.label)
        elif entry:
            self.task_var.set(entry.task_name)
        if entry:
            self.notes_text.insert("1.0", entry.notes)
        self._recalculate()
        self.show(master)

    def _build(self) -> None:
        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text="Task").grid(row=0, column=0, sticky="w")
        self.task_combo = ttk.Combobox(frame, textvariable=self.task_var, width=40)
        self.task_combo.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(2, 10))

        ttk.Label(frame, text="What did you do? (optional)").grid(row=2, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.description_var, width=40).grid(
            row=3, column=0, columnspan=3, sticky="ew", pady=(2, 10)
        )

        grid = ttk.Frame(frame)
        grid.grid(row=4, column=0, columnspan=3, sticky="ew")
        for index, (label, var, width) in enumerate(
            (("Date", self.date_var, 12), ("Start", self.start_var, 8), ("End", self.end_var, 8))
        ):
            ttk.Label(grid, text=label).grid(row=0, column=index, sticky="w")
            field = ttk.Entry(grid, textvariable=var, width=width)
            field.grid(row=1, column=index, sticky="ew", padx=(0, 8))
            field.bind("<KeyRelease>", lambda _event: self._recalculate())
        ttk.Label(grid, text="or duration").grid(row=0, column=3, sticky="w")
        duration_entry = ttk.Entry(grid, textvariable=self.duration_var, width=10)
        duration_entry.grid(row=1, column=3, sticky="ew")
        duration_entry.bind("<KeyRelease>", lambda _event: self._duration_changed())

        ttk.Label(frame, textvariable=self.summary_var, style="Muted.TLabel").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )

        ttk.Label(frame, text="Notes").grid(row=6, column=0, sticky="w", pady=(10, 2))
        self.notes_text = tk.Text(
            frame, height=3, width=40, bg=theme.CARD_ALT, fg=theme.FG, insertbackground=theme.FG,
            relief="flat", highlightthickness=1, highlightbackground=theme.BORDER, wrap="word",
            padx=6, pady=6, font=theme.body_font(),
        )
        self.notes_text.grid(row=7, column=0, columnspan=3, sticky="ew")

        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self.close).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Save", command=lambda: self._save(False)).pack(side="left",
                                                                                padx=(0, 8))
        ttk.Button(buttons, text="Save & send to Outlook", style="Accent.TButton",
                   command=lambda: self._save(True)).pack(side="left")

    def _task_choices(self) -> None:
        self.task_combo["values"] = [t.label for t in self.store.active_tasks()]

    # ------------------------------------------------------------- helpers
    def _duration_changed(self) -> None:
        """Typing a duration moves the end time relative to the start."""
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
        self.summary_var.set(f"{start:%H:%M} - {end:%H:%M}  ({format_hm(length)})")

    def _recalculate(self) -> None:
        try:
            start, end = self._times()
        except ValueError as exc:
            self.summary_var.set(str(exc))
            return
        self.summary_var.set(f"{start:%a %d %b %H:%M} - {end:%H:%M}  ({format_hm(end - start)})")

    def _times(self):
        date = parse_date_input(self.date_var.get())
        start = combine(date, self.start_var.get())
        end = combine(date, self.end_var.get())
        if end <= start:
            end += timedelta(days=1)
        return start, end

    def _resolve_task(self) -> tuple[str, str]:
        """Match the typed text to a task, creating one if it is new."""
        text = self.task_var.get().strip()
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


class TasksDialog(ModalDialog):
    """Add, rename and remove the tasks that appear in the timer dropdown."""

    def __init__(self, master, store: Store, on_change: Callable[[], None]) -> None:
        super().__init__(master, "Tasks")
        self.store = store
        self.on_change = on_change

        self.name_var = tk.StringVar()
        self.project_var = tk.StringVar()
        self.categories_var = tk.StringVar()

        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Your tasks", style="Heading.TLabel").grid(row=0, column=0,
                                                                        columnspan=4, sticky="w")

        self.tree = ttk.Treeview(frame, columns=("project", "categories"), show="tree headings",
                                 height=9, selectmode="browse")
        self.tree.heading("#0", text="Task")
        self.tree.heading("project", text="Project")
        self.tree.heading("categories", text="Outlook categories")
        self.tree.column("#0", width=170)
        self.tree.column("project", width=110)
        self.tree.column("categories", width=130)
        self.tree.grid(row=1, column=0, columnspan=4, sticky="nsew", pady=(10, 10))
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._selected())

        ttk.Label(frame, text="Task name").grid(row=2, column=0, sticky="w")
        ttk.Label(frame, text="Project").grid(row=2, column=1, sticky="w")
        ttk.Label(frame, text="Categories").grid(row=2, column=2, sticky="w")
        ttk.Entry(frame, textvariable=self.name_var, width=22).grid(row=3, column=0, sticky="ew",
                                                                   padx=(0, 8))
        ttk.Entry(frame, textvariable=self.project_var, width=16).grid(row=3, column=1, sticky="ew",
                                                                      padx=(0, 8))
        ttk.Entry(frame, textvariable=self.categories_var, width=16).grid(row=3, column=2,
                                                                         sticky="ew", padx=(0, 8))
        ttk.Button(frame, text="Add / update", style="Accent.TButton",
                   command=self._add_or_update).grid(row=3, column=3, sticky="ew")

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(12, 0))
        ttk.Button(buttons, text="Remove selected", command=self._remove).pack(side="left")
        ttk.Button(buttons, text="Clear form", command=self._clear).pack(side="left", padx=8)
        ttk.Button(buttons, text="Done", command=self.close).pack(side="right")

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self._reload()
        self.show(master)

    def _reload(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for task in self.store.active_tasks():
            self.tree.insert("", "end", iid=task.id, text=task.name,
                             values=(task.project, task.categories))

    def _selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        task = self.store.task_by_id(selection[0])
        if task:
            self.name_var.set(task.name)
            self.project_var.set(task.project)
            self.categories_var.set(task.categories)

    def _clear(self) -> None:
        self.name_var.set("")
        self.project_var.set("")
        self.categories_var.set("")
        self.tree.selection_remove(self.tree.selection())

    def _add_or_update(self) -> None:
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("Name needed", "Give the task a name.", parent=self)
            return
        selection = self.tree.selection()
        if selection:
            task = self.store.task_by_id(selection[0])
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
        self._reload()
        self.on_change()

    def _remove(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        task = self.store.task_by_id(selection[0])
        if task and messagebox.askyesno("Remove task", f"Remove '{task.label}'?", parent=self):
            self.store.remove_task(task.id)
            self._clear()
            self._reload()
            self.on_change()


class SettingsDialog(ModalDialog):
    """Defaults for exporting, rounding and how the widget behaves."""

    BACKEND_LABELS = [
        ("Choose automatically", "auto"),
        ("Outlook desktop (Windows)", "outlook_com"),
        ("Outlook / Microsoft 365 (online)", "graph"),
        ("Outlook via .ics file", "ics"),
    ]
    ROUNDING = [("Exact minutes", 1), ("5 minutes", 5), ("6 minutes (0.1h)", 6),
                ("10 minutes", 10), ("15 minutes", 15), ("30 minutes", 30)]

    def __init__(self, master, store: Store, on_change: Callable[[], None]) -> None:
        super().__init__(master, "Settings")
        self.store = store
        self.on_change = on_change

        backend_lookup = {value: label for label, value in self.BACKEND_LABELS}
        rounding_lookup = {value: label for label, value in self.ROUNDING}
        self.backend_var = tk.StringVar(
            value=backend_lookup.get(store.get("export_backend"), "Choose automatically")
        )
        self.rounding_var = tk.StringVar(
            value=rounding_lookup.get(store.get("round_to_minutes"), "15 minutes")
        )
        self.prompt_var = tk.BooleanVar(value=bool(store.get("prompt_export_after_stop")))
        self.open_ics_var = tk.BooleanVar(value=bool(store.get("open_ics_after_export")))
        self.on_top_var = tk.BooleanVar(value=bool(store.get("always_on_top")))
        self.client_id_var = tk.StringVar(value=store.get("graph_client_id", ""))
        self.tenant_var = tk.StringVar(value=store.get("graph_tenant", "common"))

        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text="Outlook connection").grid(row=0, column=0, sticky="w")
        ttk.Combobox(frame, textvariable=self.backend_var, state="readonly", width=38,
                     values=[label for label, _ in self.BACKEND_LABELS]).grid(
            row=1, column=0, sticky="ew", pady=(2, 4)
        )
        ttk.Label(
            frame,
            text=("Automatic uses Outlook desktop when it is available, then Microsoft 365, "
                  "then a calendar file."),
            style="Muted.TLabel", wraplength=380, justify="left",
        ).grid(row=2, column=0, sticky="w", pady=(0, 12))

        ttk.Label(frame, text="Round entry times to").grid(row=3, column=0, sticky="w")
        ttk.Combobox(frame, textvariable=self.rounding_var, state="readonly", width=38,
                     values=[label for label, _ in self.ROUNDING]).grid(row=4, column=0,
                                                                       sticky="ew", pady=(2, 12))

        ttk.Checkbutton(frame, text="Ask to send to Outlook when I stop the timer",
                        variable=self.prompt_var).grid(row=5, column=0, sticky="w")
        ttk.Checkbutton(frame, text="Open the calendar file in Outlook after saving it",
                        variable=self.open_ics_var).grid(row=6, column=0, sticky="w", pady=(4, 0))
        ttk.Checkbutton(frame, text="Keep the widget on top of other windows",
                        variable=self.on_top_var).grid(row=7, column=0, sticky="w", pady=(4, 12))

        ttk.Separator(frame, orient="horizontal").grid(row=8, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(frame, text="Microsoft 365 sign-in (only for the online connection)").grid(
            row=9, column=0, sticky="w"
        )
        ttk.Label(
            frame,
            text=("You sign in through your browser the first time you export; the widget "
                  "keeps no password."),
            style="Muted.TLabel", wraplength=380, justify="left",
        ).grid(row=10, column=0, sticky="w", pady=(2, 0))
        ttk.Label(frame, text="Application (client) id").grid(row=11, column=0, sticky="w",
                                                              pady=(10, 2))
        ttk.Entry(frame, textvariable=self.client_id_var, width=44).grid(row=12, column=0,
                                                                        sticky="ew")
        ttk.Label(frame, text="Tenant (common, organizations, or your tenant id)").grid(
            row=13, column=0, sticky="w", pady=(8, 2)
        )
        ttk.Entry(frame, textvariable=self.tenant_var, width=44).grid(row=14, column=0, sticky="ew")
        ttk.Label(frame, text="See the README for the one-off app registration steps.",
                  style="Muted.TLabel").grid(row=15, column=0, sticky="w", pady=(6, 0))

        buttons = ttk.Frame(frame)
        buttons.grid(row=16, column=0, sticky="e", pady=(16, 0))
        ttk.Button(buttons, text="Sign out of Microsoft 365",
                   command=self._sign_out).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Cancel", command=self.close).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._save).pack(
            side="left"
        )
        self.show(master)

    def _sign_out(self) -> None:
        from ..exporters.graph import TokenCache

        TokenCache().clear()
        messagebox.showinfo("Signed out", "You will be asked to sign in on the next export.",
                            parent=self)

    def _save(self) -> None:
        backend = dict(self.BACKEND_LABELS).get(self.backend_var.get(), "auto")
        rounding = dict(self.ROUNDING).get(self.rounding_var.get(), 15)
        self.store.update_settings(
            {
                "export_backend": backend,
                "round_to_minutes": rounding,
                "prompt_export_after_stop": self.prompt_var.get(),
                "open_ics_after_export": self.open_ics_var.get(),
                "always_on_top": self.on_top_var.get(),
                "graph_client_id": self.client_id_var.get().strip(),
                "graph_tenant": self.tenant_var.get().strip() or "common",
            }
        )
        self.close()
        self.on_change()
