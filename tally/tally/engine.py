"""Orchestration: scan a day, propose entries, write approved ones back.

This is the only module that knows about all the others, which keeps the
dependency direction one-way and the pieces individually testable.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from .activity.redact import Redactor
from .activity.sessionizer import merge_adjacent, sessionize
from .backends import get_backend
from .config import Config
from .models import ActivityBlock, EntryStatus, SourceItem, TimeEntry
from .storage import Store
from .suggest.classifier import Classifier
from .suggest.matcher import Matcher
from .suggest.narrative import Narrator


def local_day_bounds(day: date) -> tuple[datetime, datetime]:
    """Midnight to midnight in the machine's timezone, expressed as UTC."""
    start_local = datetime.combine(day, time.min).astimezone()
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


class TallyEngine:
    def __init__(
        self,
        config: Config,
        store: Store | None = None,
        backend=None,
        classifier: Classifier | None = None,
    ):
        self.config = config
        self.store = store or Store(config.db_path)
        self.classifier = classifier or Classifier.from_file(config.rules_path)
        self._backend = backend
        self._calendar_id = ""

        self.narrator = Narrator(
            mode=config.narrative.mode,
            model=config.narrative.model,
            api_key=config.narrative.api_key,
            max_words=config.narrative.max_words,
        )
        self.redactor = Redactor(
            config.tracking.redact_title_patterns,
            config.tracking.ignore_executables,
        )

    # ---------------------------------------------------------------- backend

    @property
    def backend(self):
        """Connect lazily so the app opens without a network round trip."""
        if self._backend is None:
            self._backend = get_backend(self.config)
            self._backend.connect()
        return self._backend

    # ------------------------------------------------------------------ steps

    def sync_outlook(self, day: date) -> tuple[int, int]:
        """Pull sent mail and meetings for ``day`` into the local store."""
        start, end = local_day_bounds(day)
        mail = self.backend.sent_mail(start, end)
        meetings = self.backend.meetings(start, end)
        self.store.upsert_source_items(mail)
        self.store.upsert_source_items(meetings)
        return len(mail), len(meetings)

    def blocks_for(self, day: date) -> list[ActivityBlock]:
        start, end = local_day_bounds(day)
        samples = self.store.samples_between(start, end)
        blocks = sessionize(
            samples,
            poll_seconds=self.config.tracking.poll_seconds,
            gap_tolerance_seconds=self.config.tracking.gap_tolerance_seconds,
            min_block_seconds=self.config.tracking.min_block_seconds,
            idle_threshold_seconds=self.config.tracking.idle_threshold_seconds,
        )
        return merge_adjacent(
            blocks, max_gap_seconds=self.config.timesheet.merge_gap_minutes * 60
        )

    def items_for(self, day: date) -> list[SourceItem]:
        start, end = local_day_bounds(day)
        return self.store.source_items_between(start, end)

    def _matcher(self) -> Matcher:
        ts = self.config.timesheet
        return Matcher(
            self.classifier,
            rounding_minutes=ts.rounding_minutes,
            minimum_entry_minutes=ts.minimum_entry_minutes,
            merge_gap_minutes=ts.merge_gap_minutes,
            default_project=ts.default_project,
            link_documents=ts.link_documents,
        )

    def suggest(self, day: date, *, persist: bool = True) -> list[TimeEntry]:
        """Build the proposed timesheet for a day.

        Entries already reviewed keep whatever the user decided: a rebuild
        refreshes timings and evidence, but the store's upsert leaves an
        accepted or rejected entry's own fields alone.
        """
        entries = self._matcher().build(
            self.blocks_for(day), self.items_for(day), narrator=self.narrator
        )
        if not persist:
            return entries

        for entry in entries:
            entry.id = self.store.save_entry(entry)

        start, end = local_day_bounds(day)
        return self.store.entries_between(start, end)

    def entries_for(self, day: date, status: EntryStatus | None = None) -> list[TimeEntry]:
        start, end = local_day_bounds(day)
        return self.store.entries_between(start, end, status)

    # ---------------------------------------------------------------- writing

    def calendar_id(self) -> str:
        if not self._calendar_id:
            self._calendar_id = self.backend.ensure_timesheet_calendar(
                self.config.timesheet.calendar_name
            )
        return self._calendar_id

    def approve(self, entry: TimeEntry) -> TimeEntry:
        """Write one entry to the Outlook timesheet calendar."""
        if not entry.narrative:
            entry.narrative = self.narrator(entry)
        entry.event_id = self.backend.write_entry(entry, self.calendar_id())
        entry.status = EntryStatus.WRITTEN
        self.store.update_entry(entry)
        return entry

    def approve_all(self, entries: list[TimeEntry]) -> tuple[int, list[str]]:
        written, errors = 0, []
        for entry in entries:
            if entry.status is EntryStatus.WRITTEN:
                continue
            try:
                self.approve(entry)
                written += 1
            except Exception as exc:
                errors.append(f"{entry.start.astimezone():%H:%M} {entry.project}: {exc}")
        return written, errors

    def reject(self, entry: TimeEntry) -> TimeEntry:
        entry.status = EntryStatus.REJECTED
        self.store.update_entry(entry)
        return entry

    # ------------------------------------------------------------ maintenance

    def purge_old_samples(self, keep_days: int = 30) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
        return self.store.purge_samples_before(cutoff)

    def day_totals(self, day: date) -> dict[str, float]:
        """Hours per project for a day, for the review header."""
        totals: dict[str, float] = {}
        for entry in self.entries_for(day):
            if entry.status is EntryStatus.REJECTED:
                continue
            totals[entry.project] = totals.get(entry.project, 0.0) + entry.hours
        return dict(sorted(totals.items(), key=lambda kv: -kv[1]))
