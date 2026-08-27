import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from timesheet_widget.models import Task, TimeEntry
from timesheet_widget.storage import Store, csv_rows
from timesheet_widget.util import now_local


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "timesheet.json"
        self.store = Store(self.path)

    def tearDown(self):
        self.dir.cleanup()

    def entry(self, hours_ago=1, minutes=60, **kwargs):
        start = now_local() - timedelta(hours=hours_ago)
        return TimeEntry(start=start, end=start + timedelta(minutes=minutes), **kwargs)

    def test_new_store_is_seeded_and_saved(self):
        self.assertTrue(self.path.exists())
        self.assertTrue(self.store.active_tasks())

    def test_fresh_store_is_seeded_with_the_boq_claim_items(self):
        from timesheet_widget.boq_tasks import TASKS

        tasks = self.store.active_tasks()
        self.assertEqual(len(tasks), len(TASKS))
        self.assertEqual(len(TASKS), 92)
        by_name = {t.name: t for t in tasks}
        self.assertIn("G15.01: Overnight accommodation", by_name)
        self.assertEqual(by_name["G15.01: Overnight accommodation"].categories,
                         "Disbursements")
        self.assertIn("P12.09: Prepare acquisition agreement and covering letter to owner",
                      by_name)
        for task in tasks:   # every entry follows the "Claim Item: Description" style
            self.assertRegex(task.name, r"^\S+: .+")

    def test_add_missing_boq_tasks_fills_gaps_without_duplicating(self):
        victim = next(t for t in self.store.active_tasks()
                      if t.name == "G15.02: Meals")
        self.store.remove_task(victim.id)
        own = self.store.add_task(Task(name="My own admin"))

        added = self.store.add_missing_boq_tasks()
        self.assertEqual(added, 1)                      # only the deleted one comes back
        names = [t.name for t in self.store.active_tasks()]
        self.assertIn("G15.02: Meals", names)
        self.assertIn(own.name, names)
        self.assertEqual(names.count("G15.02: Meals"), 1)

        self.assertEqual(self.store.add_missing_boq_tasks(), 0)   # idempotent

    def test_boq_restore_leaves_archived_tasks_archived(self):
        task = next(t for t in self.store.active_tasks() if t.name == "G15.03: Flight costs")
        self.store.add_entry(self.entry(task_id=task.id, task_name=task.name))
        self.store.remove_task(task.id)                 # archives, because it has entries
        self.assertEqual(self.store.add_missing_boq_tasks(), 0)
        self.assertTrue(self.store.task_by_id(task.id).archived)

    def test_entries_survive_a_restart(self):
        entry = self.store.add_entry(self.entry(task_name="Board pack"))
        reopened = Store(self.path)
        restored = reopened.entry_by_id(entry.id)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.task_name, "Board pack")
        # Times are stored to the second - microseconds are not meaningful here.
        self.assertEqual(restored.start, entry.start.replace(microsecond=0))
        self.assertEqual(restored.duration, timedelta(hours=1))

    def test_running_timer_survives_a_restart(self):
        task = self.store.add_task(Task(name="Deep work"))
        self.store.start_running(task, "Grant application")
        reopened = Store(self.path)
        self.assertIsNotNone(reopened.running_since())
        self.assertEqual(reopened.running["task_id"], task.id)
        reopened.clear_running()
        self.assertIsNone(Store(self.path).running_since())

    def test_removing_a_used_task_archives_it(self):
        task = self.store.add_task(Task(name="Payroll"))
        self.store.add_entry(self.entry(task_id=task.id, task_name=task.label))
        self.store.remove_task(task.id)
        self.assertTrue(self.store.task_by_id(task.id).archived)
        self.assertNotIn(task.id, [t.id for t in self.store.active_tasks()])

    def test_removing_an_unused_task_deletes_it(self):
        task = self.store.add_task(Task(name="Scratch"))
        self.store.remove_task(task.id)
        self.assertIsNone(self.store.task_by_id(task.id))

    def test_totals_cover_today_and_the_week(self):
        midday = now_local().replace(hour=12, minute=0, second=0, microsecond=0)
        self.store.add_entry(TimeEntry(start=midday, end=midday + timedelta(minutes=90)))
        self.store.add_entry(TimeEntry(start=midday - timedelta(days=20),
                                       end=midday - timedelta(days=20) + timedelta(hours=2)))
        self.assertEqual(self.store.today_total(), timedelta(minutes=90))
        self.assertGreaterEqual(self.store.week_total(), timedelta(minutes=90))

    def test_corrupt_file_is_backed_up_not_lost(self):
        self.path.write_text("{not json", encoding="utf-8")
        store = Store(self.path)
        self.assertTrue(store.active_tasks())
        self.assertTrue(list(self.path.parent.glob("timesheet.corrupt-*.json")))

    def test_entries_are_listed_newest_first(self):
        old = self.store.add_entry(self.entry(hours_ago=9, task_name="old"))
        new = self.store.add_entry(self.entry(hours_ago=1, task_name="new"))
        self.assertEqual([e.id for e in self.store.recent_entries(2)], [new.id, old.id])

    def test_csv_rows_have_a_header_and_one_row_per_entry(self):
        self.store.add_entry(self.entry(task_name="Board pack", description="Q3"))
        rows = csv_rows(self.store.entries)
        self.assertEqual(rows[0][0], "Date")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][3], "1.00")


if __name__ == "__main__":
    unittest.main()
