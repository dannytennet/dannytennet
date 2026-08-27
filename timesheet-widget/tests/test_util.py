import unittest
from datetime import datetime, timedelta, timezone

from timesheet_widget import util


class ParsingTests(unittest.TestCase):
    def test_parse_time_formats(self):
        cases = {
            "9": (9, 0), "09:05": (9, 5), "0905": (9, 5), "9.30": (9, 30),
            "2:15pm": (14, 15), "12am": (0, 0), "12pm": (12, 0), " 7:45 ": (7, 45),
        }
        for text, expected in cases.items():
            self.assertEqual(util.parse_time_input(text), expected, text)

    def test_parse_time_rejects_nonsense(self):
        for text in ("", "abc", "25:00", "9:99"):
            with self.assertRaises(ValueError):
                util.parse_time_input(text)

    def test_parse_date_formats(self):
        today = util.now_local().replace(hour=0, minute=0, second=0, microsecond=0)
        self.assertEqual(util.parse_date_input("today").date(), today.date())
        self.assertEqual(util.parse_date_input("yesterday").date(), (today - timedelta(days=1)).date())
        self.assertEqual(util.parse_date_input("2026-08-27").date(), datetime(2026, 8, 27).date())
        self.assertEqual(util.parse_date_input("27/08/2026").date(), datetime(2026, 8, 27).date())
        with self.assertRaises(ValueError):
            util.parse_date_input("next tuesday")

    def test_parse_duration_formats(self):
        cases = {
            "90": timedelta(minutes=90), "1:30": timedelta(minutes=90),
            "1h30": timedelta(minutes=90), "1h 30m": timedelta(minutes=90),
            "45m": timedelta(minutes=45), "1.5h": timedelta(minutes=90), "2h": timedelta(hours=2),
        }
        for text, expected in cases.items():
            self.assertEqual(util.parse_duration_input(text), expected, text)
        for text in ("", "soon", "0m"):
            with self.assertRaises(ValueError):
                util.parse_duration_input(text)


class RoundingTests(unittest.TestCase):
    def setUp(self):
        self.tz = timezone(timedelta(hours=1))

    def at(self, hour, minute, second=0):
        return datetime(2026, 8, 27, hour, minute, second, tzinfo=self.tz)

    def test_duration_is_rounded_up_to_a_whole_step(self):
        start, end = util.round_entry_times(self.at(9, 7, 30), self.at(9, 38), 15)
        self.assertEqual((start.hour, start.minute), (9, 15))   # nearest step to 09:07:30
        self.assertEqual(end - start, timedelta(minutes=45))    # 30.5 minutes -> 45

    def test_a_whole_number_of_steps_is_left_alone(self):
        start, end = util.round_entry_times(self.at(9, 0), self.at(9, 30), 15)
        self.assertEqual(end - start, timedelta(minutes=30))

    def test_short_entry_keeps_one_step(self):
        start, end = util.round_entry_times(self.at(9, 2), self.at(9, 3), 15)
        self.assertEqual(end - start, timedelta(minutes=15))

    def test_exact_minutes_only_drops_seconds(self):
        start, end = util.round_entry_times(self.at(9, 2, 30), self.at(9, 3, 45), 1)
        self.assertEqual((start.second, end.second), (0, 0))
        self.assertEqual(end - start, timedelta(minutes=1))

    def test_round_dt_modes(self):
        self.assertEqual(util.round_dt(self.at(9, 8), 15, "down").minute, 0)
        self.assertEqual(util.round_dt(self.at(9, 8), 15, "up").minute, 15)
        self.assertEqual(util.round_dt(self.at(9, 8), 15, "nearest").minute, 15)
        self.assertEqual(util.round_dt(self.at(9, 6), 15, "nearest").minute, 0)


class FormattingTests(unittest.TestCase):
    def test_clock_and_summary_text(self):
        self.assertEqual(util.format_duration(timedelta(seconds=3909)), "1:05:09")
        self.assertEqual(util.format_duration(timedelta(seconds=-5)), "0:00:00")
        self.assertEqual(util.format_hm(timedelta(minutes=135)), "2h 15m")
        self.assertEqual(util.format_hm(timedelta(minutes=120)), "2h")
        self.assertEqual(util.format_hm(timedelta(minutes=45)), "45m")

    def test_datetime_roundtrip_keeps_the_offset(self):
        moment = datetime(2026, 8, 27, 9, 30, tzinfo=timezone(timedelta(hours=2)))
        restored = util.parse_dt(util.format_dt(moment))
        self.assertEqual(restored, moment)
        self.assertIsNone(util.parse_dt(None))


if __name__ == "__main__":
    unittest.main()
