"""UI smoke tests. Skipped automatically when Tk cannot open a display."""

import os
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

try:
    import tkinter as tk

    _root = tk.Tk()
    _root.destroy()
    TK_AVAILABLE = True
except Exception:  # pragma: no cover - headless machines without a display
    TK_AVAILABLE = False

if TK_AVAILABLE:
    from timesheet_widget.models import TimeEntry
    from timesheet_widget.storage import Store
    from timesheet_widget.ui.dialogs import ManualEntryDialog
    from timesheet_widget.ui.export_dialog import ExportDialog, SignInNotice
    from timesheet_widget.ui.main_window import TimesheetWidget
    from timesheet_widget.util import now_local


@unittest.skipUnless(TK_AVAILABLE, "no display available")
class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = Store(Path(self.dir.name) / "timesheet.json")
        self.store.set("open_ics_after_export", False)
        self.widget = TimesheetWidget(self.store)
        self.widget.update()
        self.addCleanup(self._destroy, self.widget)

    def pump(self, times=40, pause=0.01):
        """Let Tk run its `after` callbacks - background loads land through them."""
        for _ in range(times):
            self.widget.update()
            time.sleep(pause)

    @staticmethod
    def _destroy(widget):
        try:
            widget.destroy()
        except tk.TclError:
            pass  # the test closed it already

    def test_starting_and_stopping_the_timer_logs_an_entry(self):
        self.store.set("prompt_export_after_stop", False)
        self.widget.task_var.set("Operations / Email & admin")
        self.widget.start_timer()
        self.assertIsNotNone(self.store.running_since())
        self.assertEqual(self.widget.timer_button.cget("text"), "Stop")

        # Pretend the timer has been running for half an hour.
        started = now_local() - timedelta(minutes=30)
        self.store.running["start"] = started.isoformat()
        self.widget.stop_timer()

        self.assertIsNone(self.store.running_since())
        self.assertEqual(len(self.store.entries), 1)
        entry = self.store.entries[0]
        self.assertEqual(entry.task_name, "Operations / Email & admin")
        self.assertEqual(entry.duration, timedelta(minutes=30))  # rounded to 15-minute steps
        self.assertEqual(self.widget.timer_button.cget("text"), "Start")

    def test_a_few_seconds_of_work_is_not_logged(self):
        self.widget.task_var.set("Deep work")
        self.widget.start_timer()
        self.widget.stop_timer()
        self.assertEqual(self.store.entries, [])
        self.assertIn("too short", self.widget.status_var.get())

    def test_discarding_the_timer_keeps_the_timesheet_clean(self):
        self.widget.task_var.set("Deep work")
        self.widget.start_timer()
        with mock.patch("timesheet_widget.ui.main_window.messagebox.askyesno", return_value=True):
            self.widget.discard_timer()
        self.assertIsNone(self.store.running_since())
        self.assertEqual(self.store.entries, [])

    def test_starting_without_a_task_asks_for_one(self):
        with mock.patch("timesheet_widget.ui.main_window.messagebox.showinfo") as info:
            self.widget.start_timer()
        info.assert_called_once()
        self.assertIsNone(self.store.running_since())

    def test_a_timer_left_running_is_picked_back_up(self):
        self.widget.task_var.set("Deep work")
        self.widget.start_timer()
        self.widget.destroy()
        reopened = TimesheetWidget(Store(self.store.path))
        self.addCleanup(self._destroy, reopened)
        reopened.update()
        self.assertEqual(reopened.timer_button.cget("text"), "Stop")
        self.assertIn("Running since", reopened.status_var.get())

    def test_manual_entry_creates_the_task_it_names(self):
        saved = []
        dialog = ManualEntryDialog(self.widget, self.store, on_saved=lambda e, x: saved.append((e, x)))
        dialog.task_var.set("Trustees / Annual report")
        dialog.description_var.set("First draft")
        dialog.date_var.set("2026-08-27")
        dialog.start_var.set("09:00")
        dialog.end_var.set("10:30")
        dialog._save(export=False)
        self.pump(5)

        self.assertEqual(len(saved), 1)
        entry = saved[0][0]
        self.assertEqual(entry.duration, timedelta(minutes=90))
        self.assertEqual(entry.description, "First draft")
        self.assertIn("Trustees / Annual report", [t.label for t in self.store.active_tasks()])
        self.assertEqual(self.store.entries[0].id, entry.id)

    def test_manual_entry_duration_field_sets_the_end_time(self):
        dialog = ManualEntryDialog(self.widget, self.store, on_saved=lambda *a: None)
        dialog.date_var.set("2026-08-27")
        dialog.start_var.set("14:00")
        dialog.duration_var.set("1h30")
        dialog._duration_changed()
        self.assertEqual(dialog.end_var.get(), "15:30")
        dialog.close()

    def test_an_entry_over_midnight_ends_the_next_day(self):
        dialog = ManualEntryDialog(self.widget, self.store, on_saved=lambda *a: None)
        dialog.date_var.set("2026-08-27")
        dialog.start_var.set("23:00")
        dialog.end_var.set("00:30")
        start, end = dialog._times()
        self.assertEqual(end - start, timedelta(minutes=90))
        self.assertEqual(end.day, 28)
        dialog.close()

    def test_exporting_writes_the_event_and_marks_the_entry(self):
        start = now_local().replace(hour=9, minute=0, second=0, microsecond=0)
        entry = self.store.add_entry(
            TimeEntry(start=start, end=start + timedelta(hours=1), task_name="Finance / Board pack")
        )
        self.widget.open_export_dialog(entry)
        dialog = next(child for child in self.widget.winfo_children()
                      if isinstance(child, ExportDialog))
        self.pump()
        self.assertEqual(dialog.backend_key, "ics")
        self.assertTrue(dialog.calendars)
        self.assertTrue(dialog.calendar_var.get())

        dialog.categories_var.set("Finance")
        dialog.reminder_var.set("15 minutes before")
        dialog._export()
        self.pump(60, pause=0.02)

        stored = self.store.entry_by_id(entry.id)
        self.assertTrue(stored.exported)
        self.assertEqual(stored.export_backend, "ics")
        self.assertEqual(self.store.get("last_calendar"), "ics:open")
        written = sorted(Path(os.environ.get("TIMESHEET_WIDGET_HOME", "")).glob("ics/*.ics")) \
            if os.environ.get("TIMESHEET_WIDGET_HOME") else []
        for path in written:
            self.assertIn("BEGIN:VEVENT", path.read_text())

    def test_export_dialog_keeps_time_edits_made_before_sending(self):
        start = now_local().replace(hour=9, minute=0, second=0, microsecond=0)
        entry = self.store.add_entry(TimeEntry(start=start, end=start + timedelta(hours=1),
                                               task_name="Deep work"))
        self.widget.open_export_dialog(entry)
        dialog = next(child for child in self.widget.winfo_children()
                      if isinstance(child, ExportDialog))
        self.pump()
        dialog.start_var.set("10:00")
        dialog.end_var.set("11:45")
        dialog._export()
        self.pump(60, pause=0.02)

        stored = self.store.entry_by_id(entry.id)
        self.assertEqual(stored.duration, timedelta(minutes=105))
        self.assertEqual(stored.start.hour, 10)

    def test_export_dialog_prefills_the_tasks_outlook_categories(self):
        from timesheet_widget.models import Task

        task = self.store.add_task(Task(name="Board pack", project="Finance",
                                        categories="Finance,Governance"))
        start = now_local().replace(hour=9, minute=0, second=0, microsecond=0)
        entry = self.store.add_entry(TimeEntry(start=start, end=start + timedelta(hours=1),
                                               task_id=task.id, task_name=task.label))
        self.widget.open_export_dialog(entry)
        dialog = next(child for child in self.widget.winfo_children()
                      if isinstance(child, ExportDialog))
        self.pump(10)
        self.assertEqual(dialog.categories_var.get(), "Finance,Governance")
        dialog._close()

    def test_a_browser_sign_in_raises_and_dismisses_its_notice(self):
        """The Graph backend signals from a worker thread; the UI thread shows it."""
        self.widget._sign_in_started("https://login.microsoftonline.com/common/oauth2/authorize")
        self.pump(70, pause=0.02)   # the queue is drained by the once-a-second tick
        notice = self.widget._sign_in_notice
        self.assertIsInstance(notice, SignInNotice)
        self.assertTrue(notice.winfo_exists())

        self.widget._sign_in_started("")   # the exporter reports the flow has finished
        self.pump(70, pause=0.02)
        self.assertIsNone(self.widget._sign_in_notice)
        self.assertFalse(notice.winfo_exists())

    def test_compact_mode_shrinks_to_a_pinned_frameless_bar(self):
        self.widget.enter_compact()
        self.pump(5)
        self.assertTrue(self.widget.compact_mode)
        self.assertTrue(bool(self.widget.overrideredirect()))
        self.assertLessEqual(self.widget.winfo_height(), 60)
        self.assertTrue(self.widget.compact_bar.pin_button.active)   # pinned by default
        self.assertTrue(self.store.get("compact_mode"))

    def test_expanding_restores_the_full_window(self):
        self.widget.enter_compact()
        self.pump(5)
        self.widget.exit_compact()
        self.pump(5)
        self.assertFalse(self.widget.compact_mode)
        self.assertFalse(bool(self.widget.overrideredirect()))
        self.assertGreater(self.widget.winfo_height(), 400)
        self.assertFalse(self.store.get("compact_mode"))

    def test_compact_bar_starts_and_stops_the_timer(self):
        self.store.set("prompt_export_after_stop", False)
        self.widget.task_field.set("Deep work")
        self.widget.enter_compact()
        self.pump(5)
        self.widget.compact_bar.timer_button.invoke()
        self.assertIsNotNone(self.store.running_since())
        self.assertEqual(self.widget.compact_bar.timer_button.cget("text"), "Stop")

        started = now_local() - timedelta(minutes=30)
        self.store.running["start"] = started.isoformat()
        self.widget.compact_bar.timer_button.invoke()
        self.assertIsNone(self.store.running_since())
        self.assertEqual(len(self.store.entries), 1)
        self.assertTrue(self.widget.compact_mode)   # no prompt, so it stays small
        self.assertEqual(self.widget.compact_bar.timer_button.cget("text"), "Start")

    def test_stopping_from_compact_expands_to_review_the_export(self):
        self.store.set("prompt_export_after_stop", True)
        self.widget.task_field.set("Deep work")
        self.widget.enter_compact()
        self.pump(5)
        self.widget.compact_bar.timer_button.invoke()
        self.store.running["start"] = (now_local() - timedelta(minutes=30)).isoformat()
        self.widget.compact_bar.timer_button.invoke()
        self.pump(10)
        self.assertFalse(self.widget.compact_mode)
        dialog = next(child for child in self.widget.winfo_children()
                      if isinstance(child, ExportDialog))
        dialog._close()

    def test_starting_from_compact_without_a_task_expands_for_the_picker(self):
        self.widget.enter_compact()
        self.pump(5)
        with mock.patch("timesheet_widget.ui.main_window.messagebox.showinfo"):
            self.widget.compact_bar.timer_button.invoke()
        self.assertFalse(self.widget.compact_mode)
        self.assertIsNone(self.store.running_since())

    def test_unpinning_the_bar_releases_always_on_top(self):
        # There is no window manager under Xvfb, so the X -topmost attribute
        # cannot be read back reliably; assert the persisted intent instead.
        self.widget.enter_compact()
        self.pump(5)
        self.widget.compact_bar.pin_button.invoke()
        self.assertFalse(self.store.get("compact_pinned"))
        self.assertFalse(self.widget.compact_bar.pin_button.active)
        self.widget.compact_bar.pin_button.invoke()
        self.assertTrue(self.store.get("compact_pinned"))
        self.assertTrue(self.widget.compact_bar.pin_button.active)

    def test_compact_choice_survives_a_restart(self):
        self.widget.enter_compact()
        self.pump(5)
        self.widget._on_close()
        reopened = TimesheetWidget(Store(self.store.path))
        self.addCleanup(self._destroy, reopened)
        reopened.update()
        self.assertTrue(reopened.compact_mode)

    def test_task_picker_lists_every_claim_item_in_one_flat_list(self):
        from timesheet_widget.ui.widgets import TaskDropdown

        tasks = self.store.active_tasks()
        picked = []
        dropdown = TaskDropdown(self.widget, tasks, picked.append, x=60, y=60, width=320)
        self.pump(3)
        try:
            self.assertEqual(dropdown.row_count, 92)
            # The panel shows a fixed window of rows; the rest scroll.
            self.assertEqual(int(dropdown.canvas["height"]),
                             TaskDropdown.MAX_VISIBLE * TaskDropdown.ROW)
            top_before = dropdown.canvas.canvasy(0)
            dropdown._scroll_by(3)
            self.assertGreater(dropdown.canvas.canvasy(0), top_before)

            dropdown._pick_index(5)
            self.assertEqual(picked, [tasks[5].label])
            self.assertFalse(dropdown.winfo_exists())   # picking closes the panel
        finally:
            if dropdown.winfo_exists():
                dropdown.close()

    def test_task_picker_escape_closes_without_picking(self):
        from timesheet_widget.ui.widgets import TaskDropdown

        picked = []
        dropdown = TaskDropdown(self.widget, self.store.active_tasks(), picked.append,
                                x=60, y=60, width=320)
        self.pump(3)
        dropdown.event_generate("<Escape>")
        self.pump(3)
        self.assertFalse(dropdown.winfo_exists())
        self.assertEqual(picked, [])

    def test_tasks_sheet_can_restore_the_boq_list(self):
        from timesheet_widget.ui.dialogs import TasksDialog

        victim = next(t for t in self.store.active_tasks() if t.name == "G15.02: Meals")
        self.store.remove_task(victim.id)
        dialog = TasksDialog(self.widget, self.store, on_change=lambda: None)
        with mock.patch("timesheet_widget.ui.dialogs.messagebox.showinfo") as info:
            dialog._add_boq()
        self.assertIn("Added 1", info.call_args[0][1])
        self.assertIn("G15.02: Meals", [t.name for t in self.store.active_tasks()])
        dialog.close()

    def test_csv_export_covers_only_the_chosen_date_range(self):
        import csv as csv_module
        from timesheet_widget.ui.dialogs import ExportCsvDialog

        base = now_local().replace(hour=9, minute=0, second=0, microsecond=0)
        inside = self.store.add_entry(TimeEntry(start=base, end=base + timedelta(hours=2),
                                                task_name="G15.01: Overnight accommodation"))
        self.store.add_entry(TimeEntry(start=base - timedelta(days=40),
                                       end=base - timedelta(days=40) + timedelta(hours=1),
                                       task_name="Too old"))

        done = []
        dialog = ExportCsvDialog(self.widget, self.store,
                                 on_done=lambda count, path: done.append((count, path)))
        self.pump(3)
        dialog.preset_var.set("Custom range")
        dialog.from_var.set(base.strftime("%Y-%m-%d"))
        dialog.to_var.set(base.strftime("%Y-%m-%d"))
        dialog._refresh_summary()
        self.assertIn("1 entry", dialog.summary_var.get())
        self.assertIn("2h", dialog.summary_var.get())

        target = Path(self.dir.name) / "range.csv"
        with mock.patch("timesheet_widget.ui.dialogs.filedialog.asksaveasfilename",
                        return_value=str(target)):
            dialog._save()
        self.pump(3)

        self.assertEqual(done, [(1, str(target))])
        with open(target, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv_module.reader(handle))
        self.assertEqual(rows[0][0], "Date")
        self.assertEqual(len(rows), 2)                       # header + the one inside entry
        self.assertIn(inside.task_name, rows[1])
        self.assertNotIn("Too old", [cell for row in rows for cell in row])

    def test_csv_export_rejects_a_backwards_range(self):
        from timesheet_widget.ui.dialogs import ExportCsvDialog

        base = now_local()
        self.store.add_entry(TimeEntry(start=base - timedelta(hours=2), end=base,
                                       task_name="Deep work"))
        dialog = ExportCsvDialog(self.widget, self.store, on_done=lambda *a: None)
        self.pump(3)
        dialog.from_var.set("2026-08-27")
        dialog.to_var.set("2026-08-01")
        with mock.patch("timesheet_widget.ui.dialogs.messagebox.showwarning") as warn, \
             mock.patch("timesheet_widget.ui.dialogs.filedialog.asksaveasfilename") as ask:
            dialog._save()
        warn.assert_called_once()
        ask.assert_not_called()
        dialog.close()

    def test_entry_list_shows_totals_and_export_state(self):
        start = now_local().replace(hour=8, minute=0, second=0, microsecond=0)
        self.store.add_entry(TimeEntry(start=start, end=start + timedelta(minutes=45),
                                       task_name="Deep work"))
        self.widget.refresh_entries()
        self.assertEqual(self.widget.entry_list.row_count, 1)
        entry = self.widget.entry_list.entries[0]
        self.assertEqual(entry.task_name, "Deep work")
        self.assertFalse(entry.exported)
        self.assertIn("Today 45m", self.widget.totals_var.get())
        # The newest entry is auto-selected so the action buttons are live.
        self.assertEqual(self.widget.entry_list.selected_id, entry.id)
        self.assertEqual(self.widget.export_button.cget("state"), "normal")


if __name__ == "__main__":
    unittest.main()
