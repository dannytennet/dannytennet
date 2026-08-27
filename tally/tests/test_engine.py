"""End-to-end test of the engine against a fake Outlook.

The fake records what would have been written, which is enough to prove the
approve/rebuild cycle behaves: no duplicate calendar events, no silent
overwriting of a decision the user already made.
"""

from datetime import datetime, date, timedelta, timezone

import pytest

from tally.config import Config
from tally.engine import TallyEngine, local_day_bounds
from tally.models import ActivitySample, EntryStatus, SourceItem, SourceKind
from tally.storage import Store
from tally.suggest.classifier import Classifier


class FakeOutlook:
    def __init__(self, mail=(), meetings=()):
        self._mail = list(mail)
        self._meetings = list(meetings)
        self.written = []
        self.calendars_created = 0

    def connect(self):
        return "Test User"

    def sent_mail(self, start, end):
        return [m for m in self._mail if start <= m.start < end]

    def meetings(self, start, end):
        return [m for m in self._meetings if m.end >= start and m.start < end]

    def ensure_timesheet_calendar(self, name):
        self.calendars_created += 1
        return "cal-1"

    def write_entry(self, entry, calendar_id):
        self.written.append((entry.fingerprint, entry.start, entry.end))
        return f"event-{len(self.written)}"


RULES = {
    "rules": [{"name": "Acme", "domains": ["acme.org"], "project": "Acme",
               "client": "Acme", "code": "ACME-1"}],
    "default": {"project": "Unassigned"},
}

DAY = date(2026, 8, 27)


def local_at(hour, minute=0):
    """A local wall-clock time on the test day, as UTC."""
    naive = datetime.combine(DAY, datetime.min.time()).replace(hour=hour, minute=minute)
    return naive.astimezone().astimezone(timezone.utc)


@pytest.fixture
def engine(tmp_path):
    config = Config()
    store = Store(tmp_path / "test.db")
    meetings = [
        SourceItem(kind=SourceKind.MEETING, external_id="mtg-1",
                   start=local_at(10), end=local_at(11),
                   subject="Acme progress call", participants=["jo@acme.org"])
    ]
    mail = [
        SourceItem(kind=SourceKind.EMAIL, external_id="mail-1",
                   start=local_at(9, 30), end=local_at(9, 30),
                   subject="RE: Acme timeline", participants=["jo@acme.org"])
    ]
    backend = FakeOutlook(mail=mail, meetings=meetings)
    eng = TallyEngine(config, store=store, backend=backend,
                      classifier=Classifier(RULES))
    return eng


def add_activity(engine, start_hour, minutes, doc="Report.docx", exe="winword.exe"):
    start = local_at(start_hour)
    for i in range(minutes * 4):  # a sample every 15s
        engine.store.add_sample(
            ActivitySample(ts=start + timedelta(seconds=i * 15), app="Word", exe=exe,
                           window_title=f"{doc} - Word", document=doc)
        )


def test_sync_pulls_mail_and_meetings(engine):
    assert engine.sync_outlook(DAY) == (1, 1)
    assert len(engine.items_for(DAY)) == 2


def test_suggest_produces_persisted_entries(engine):
    engine.sync_outlook(DAY)
    add_activity(engine, 14, 60)
    entries = engine.suggest(DAY)
    assert entries
    assert all(e.id for e in entries)
    assert any(e.client == "Acme" for e in entries)


def test_rescanning_a_day_does_not_duplicate_entries(engine):
    engine.sync_outlook(DAY)
    add_activity(engine, 14, 60)
    first = engine.suggest(DAY)
    second = engine.suggest(DAY)
    assert len(first) == len(second)
    assert {e.fingerprint for e in first} == {e.fingerprint for e in second}


def test_approving_writes_one_event_per_entry(engine):
    engine.sync_outlook(DAY)
    entries = engine.suggest(DAY)
    written, errors = engine.approve_all(entries)
    assert not errors
    assert written == len(entries)
    assert len(engine.backend.written) == len(entries)


def test_approved_entries_are_not_written_twice(engine):
    engine.sync_outlook(DAY)
    entries = engine.suggest(DAY)
    engine.approve_all(entries)
    count_after_first = len(engine.backend.written)

    engine.approve_all(engine.entries_for(DAY))
    assert len(engine.backend.written) == count_after_first


def test_a_rebuild_does_not_overwrite_a_user_edit(engine):
    """Editing an entry then re-scanning must not silently revert the edit."""
    engine.sync_outlook(DAY)
    entry = engine.suggest(DAY)[0]
    entry.project = "Hand-picked project"
    entry.status = EntryStatus.ACCEPTED
    engine.store.update_entry(entry)

    engine.suggest(DAY)
    reloaded = [e for e in engine.entries_for(DAY) if e.fingerprint == entry.fingerprint][0]
    assert reloaded.project == "Hand-picked project"


def test_rejecting_an_entry_keeps_it_out_of_the_totals(engine):
    engine.sync_outlook(DAY)
    entries = engine.suggest(DAY)
    rejected = entries[0]
    before = engine.day_totals(DAY).get(rejected.project, 0.0)

    engine.reject(rejected)

    after = engine.day_totals(DAY).get(rejected.project, 0.0)
    assert after == pytest.approx(before - rejected.hours)


def test_day_totals_group_by_project(engine):
    engine.sync_outlook(DAY)
    add_activity(engine, 14, 60)
    engine.suggest(DAY)
    totals = engine.day_totals(DAY)
    assert totals
    assert all(isinstance(v, float) for v in totals.values())


def test_local_day_bounds_span_exactly_24_hours():
    start, end = local_day_bounds(DAY)
    assert end - start == timedelta(days=1)
    assert start.tzinfo is timezone.utc


def test_purge_removes_only_old_samples(engine):
    stale = datetime.now(timezone.utc) - timedelta(days=90)
    for i in range(4):
        engine.store.add_sample(
            ActivitySample(ts=stale + timedelta(seconds=i * 15), app="Word",
                           exe="winword.exe", window_title="Old - Word", document="Old")
        )
    engine.store.add_sample(
        ActivitySample(ts=datetime.now(timezone.utc), app="Word", exe="winword.exe",
                       window_title="Fresh - Word", document="Fresh")
    )
    removed = engine.purge_old_samples(keep_days=30)
    assert removed == 4
    remaining = engine.store.samples_between(
        datetime.now(timezone.utc) - timedelta(hours=1),
        datetime.now(timezone.utc) + timedelta(hours=1),
    )
    assert len(remaining) == 1
