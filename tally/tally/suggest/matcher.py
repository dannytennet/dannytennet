"""Reconstruct a working day as a list of proposed time entries.

The shape of the problem: three streams of evidence arrive on the same
timeline and have to be reconciled into non-overlapping billable segments.

  meetings   authoritative - they have a real start and end
  activity   continuous but ambiguous - it says what, not why
  sent mail  a point in time - it proves work happened, but the effort that
             produced it sits *before* the timestamp

The priority is meetings > activity > inferred drafting time, because that is
the descending order of how much each one can be trusted. Meetings therefore
carve their span out of the activity timeline rather than competing with it.

Everything in this module is pure: it takes data in and returns entries, which
is what lets the tests cover the awkward cases.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..models import (
    ActivityBlock,
    Evidence,
    SourceItem,
    SourceKind,
    TimeEntry,
)
from .classifier import Classification, Classifier, MatchContext
from .linker import best_link, build_idf

Interval = tuple[datetime, datetime]


def subtract(span: Interval, holes: list[Interval]) -> list[Interval]:
    """Remove ``holes`` from ``span``, returning what survives."""
    pieces = [span]
    for hole_start, hole_end in sorted(holes):
        out: list[Interval] = []
        for start, end in pieces:
            if hole_end <= start or hole_start >= end:
                out.append((start, end))
                continue
            if start < hole_start:
                out.append((start, hole_start))
            if hole_end < end:
                out.append((hole_end, end))
        pieces = out
    return [(s, e) for s, e in pieces if e > s]


def merge_intervals(intervals: list[Interval]) -> list[Interval]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    out = [ordered[0]]
    for start, end in ordered[1:]:
        last_start, last_end = out[-1]
        if start <= last_end:
            out[-1] = (last_start, max(last_end, end))
        else:
            out.append((start, end))
    return out


@dataclass
class Segment:
    """A candidate slice of the day, before classification and merging."""

    start: datetime
    end: datetime
    context: MatchContext = field(default_factory=MatchContext)
    evidence: list[Evidence] = field(default_factory=list)
    has_meeting: bool = False
    has_email: bool = False
    has_activity: bool = False
    linked: bool = False   # attributed indirectly, by name similarity

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0


class Matcher:
    def __init__(
        self,
        classifier: Classifier,
        *,
        rounding_minutes: int = 6,
        minimum_entry_minutes: int = 6,
        merge_gap_minutes: int = 10,
        email_effort_minutes: int = 6,
        default_project: str = "Unassigned",
        link_documents: bool = True,
    ):
        self.classifier = classifier
        self.link_documents = link_documents
        self.rounding = max(1, rounding_minutes)
        self.minimum = max(1, minimum_entry_minutes)
        self.merge_gap = timedelta(minutes=merge_gap_minutes)
        self.email_effort = timedelta(minutes=email_effort_minutes)
        self.default_project = default_project

    # ------------------------------------------------------------- evidence

    def _meeting_segment(self, item: SourceItem) -> Segment:
        return Segment(
            start=item.start,
            end=item.end,
            context=MatchContext(
                subject=item.subject,
                participants=list(item.participants),
                domains=item.domains,
                categories=list(item.categories),
                app="Teams" if "teams" in item.preview.lower() else "",
            ),
            evidence=[
                Evidence(
                    kind=SourceKind.MEETING,
                    label=item.subject,
                    start=item.start,
                    end=item.end,
                    detail=self._people_summary(item.participants),
                    ref=item.external_id,
                )
            ],
            has_meeting=True,
        )

    def _activity_segment(self, block: ActivityBlock, span: Interval) -> Segment:
        start, end = span
        detail = block.document or block.url or block.title
        return Segment(
            start=start,
            end=end,
            context=MatchContext(
                title=block.title,
                document=block.document or "",
                url=block.url or "",
                app=block.app,
            ),
            evidence=[
                Evidence(
                    kind=SourceKind.ACTIVITY,
                    label=f"{block.app}: {detail}" if detail else block.app,
                    start=start,
                    end=end,
                    detail=f"{(end - start).total_seconds() / 60:.0f} min",
                    ref=block.document or block.exe,
                )
            ],
            has_activity=True,
        )

    @staticmethod
    def _people_summary(participants: list[str], limit: int = 3) -> str:
        if not participants:
            return ""
        names = [p.split("@")[0].replace(".", " ").title() for p in participants[:limit]]
        extra = len(participants) - len(names)
        return ", ".join(names) + (f" +{extra}" if extra > 0 else "")

    # -------------------------------------------------------------- assembly

    def build_segments(
        self, blocks: list[ActivityBlock], items: list[SourceItem]
    ) -> list[Segment]:
        meetings = [i for i in items if i.kind is SourceKind.MEETING]
        emails = [i for i in items if i.kind is SourceKind.EMAIL]

        segments = [self._meeting_segment(m) for m in meetings]
        meeting_spans = merge_intervals([(m.start, m.end) for m in meetings])

        # Activity only fills the time meetings do not already claim.
        for block in blocks:
            for span in subtract((block.start, block.end), meeting_spans):
                if (span[1] - span[0]).total_seconds() >= 30:
                    segments.append(self._activity_segment(block, span))

        segments.sort(key=lambda s: s.start)
        self._attach_emails(segments, emails)
        return sorted(segments, key=lambda s: s.start)

    def _attach_emails(self, segments: list[Segment], emails: list[SourceItem]) -> None:
        """Fold each sent message into the segment it belongs to.

        A message sent at 11:04 while Outlook was in the foreground is evidence
        about that block, not a separate entry. Only when nothing was being
        recorded do we infer a short drafting segment ending at the send time.
        """
        for email in emails:
            host = next(
                (s for s in segments if s.start <= email.start <= s.end), None
            )
            evidence = Evidence(
                kind=SourceKind.EMAIL,
                label=f"Sent: {email.subject}",
                start=email.start,
                end=email.start,
                detail=self._people_summary(email.participants),
                ref=email.external_id,
            )
            email_ctx = MatchContext(
                subject=email.subject,
                participants=list(email.participants),
                domains=email.domains,
                categories=list(email.categories),
            )
            if host is not None:
                host.evidence.append(evidence)
                host.context = host.context.merged(email_ctx)
                host.has_email = True
                continue

            inferred_start = email.start - self.email_effort
            # Do not let inferred drafting time run backwards into a segment
            # that is already accounted for.
            earlier = [s for s in segments if s.end <= email.start]
            if earlier:
                inferred_start = max(inferred_start, earlier[-1].end)
            if inferred_start >= email.start:
                inferred_start = email.start - timedelta(minutes=1)
            segments.append(
                Segment(
                    start=inferred_start,
                    end=email.start,
                    context=email_ctx,
                    evidence=[evidence],
                    has_email=True,
                )
            )
            segments.sort(key=lambda s: s.start)

    # --------------------------------------------------------------- merging

    def link_orphans(self, segments: list[Segment], items: list[SourceItem]) -> int:
        """Give unattributable document work the context of a related item.

        Only segments that have no evidence of their own and that no rule
        recognises are candidates - anything already explained is left alone.
        Inheriting the matched item's context (its subject, participants and
        categories) means the ordinary rules do the actual classifying, so a
        linked entry is attributed for exactly the same reason a direct one is.
        """
        if not self.link_documents or not items:
            return 0

        idf = build_idf(items)
        linked = 0
        for segment in segments:
            if segment.has_meeting or segment.has_email:
                continue
            if self.classifier.classify(segment.context).matched:
                continue

            name = segment.context.document or segment.context.title
            link = best_link(name, segment.start, items, idf=idf)
            if link is None:
                continue

            inherited = MatchContext(
                subject=link.item.subject,
                participants=list(link.item.participants),
                domains=link.item.domains,
                categories=list(link.item.categories),
            )
            if not self.classifier.classify(inherited).matched:
                # The related item is no better attributed than we are.
                continue

            segment.context = segment.context.merged(inherited)
            segment.linked = True
            segment.evidence.append(
                Evidence(
                    kind=link.item.kind,
                    label=f"Related: {link.item.subject}",
                    start=link.item.start,
                    end=link.item.end,
                    detail=link.reason(),
                    ref=link.item.external_id,
                    inferred=True,
                )
            )
            linked += 1
        return linked

    def classify_segments(
        self, segments: list[Segment]
    ) -> list[tuple[Segment, Classification]]:
        return [(s, self.classifier.classify(s.context)) for s in segments]

    def merge(
        self, classified: list[tuple[Segment, Classification]]
    ) -> list[tuple[Segment, Classification]]:
        """Join neighbouring segments that belong to the same piece of work."""
        if not classified:
            return []
        out = [classified[0]]
        for segment, classification in classified[1:]:
            last_segment, last_class = out[-1]
            same_work = (
                last_class.project,
                last_class.client,
                last_class.code,
            ) == (classification.project, classification.client, classification.code)
            # A meeting is never merged with anything, in either direction. It
            # is a discrete event with a real start and end, and swallowing the
            # work either side of it would both inflate the meeting and hide
            # what actually happened.
            involves_meeting = last_segment.has_meeting or segment.has_meeting
            close = segment.start - last_segment.end <= self.merge_gap
            if same_work and close and not involves_meeting:
                last_segment.end = max(last_segment.end, segment.end)
                last_segment.evidence.extend(segment.evidence)
                last_segment.context = last_segment.context.merged(segment.context)
                last_segment.has_email |= segment.has_email
                last_segment.has_activity |= segment.has_activity
                last_segment.has_meeting |= segment.has_meeting
            else:
                out.append((segment, classification))
        return out

    # -------------------------------------------------------------- rounding

    def _round_up(self, minutes: float) -> int:
        step = self.rounding
        target = max(minutes, self.minimum)
        return int(-(-target // step) * step)

    def apply_rounding(
        self, classified: list[tuple[Segment, Classification]]
    ) -> None:
        """Round each segment up to the billing increment, in place.

        Expansion is capped at the following segment's start so rounding can
        never invent an overlap - a timesheet that double-books an hour is
        worse than one that is six minutes short.
        """
        for index, (segment, _) in enumerate(classified):
            rounded = self._round_up(segment.minutes)
            new_end = segment.start + timedelta(minutes=rounded)
            if index + 1 < len(classified):
                next_start = classified[index + 1][0].start
                if new_end > next_start:
                    new_end = max(segment.end, next_start)
            segment.end = new_end

    # --------------------------------------------------------------- scoring

    @staticmethod
    def score(segment: Segment, classification: Classification) -> float:
        base = 0.30
        if segment.has_meeting:
            base = 0.90
        elif segment.has_email and segment.has_activity:
            base = 0.80
        elif segment.has_email:
            base = 0.65
        elif segment.has_activity:
            base = 0.55
        if segment.linked:
            # Attributed by inference, not by direct evidence - worth a look.
            base -= 0.15
        if not classification.matched:
            # We know when the work happened, but not what to bill it to.
            base -= 0.25
        # Corroboration from several sources is worth a little more.
        base += min(0.05 * (len(segment.evidence) - 1), 0.10)
        return round(max(0.05, min(base, 0.97)), 2)

    @staticmethod
    def fingerprint(segment: Segment, classification: Classification) -> str:
        """Stable id so re-scanning a day updates entries instead of cloning them.

        Built from the evidence rather than the clock, because rounding and
        merging can shift a start time between runs while the underlying
        emails, meetings and documents stay the same.
        """
        refs = sorted({e.ref for e in segment.evidence if e.ref})
        seed = "|".join(
            [
                segment.start.astimezone().strftime("%Y-%m-%d"),
                classification.project,
                classification.code,
                *refs,
            ]
        )
        if not refs:
            seed += "|" + segment.start.astimezone().strftime("%H%M")
        return hashlib.sha1(seed.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ main

    def build(
        self,
        blocks: list[ActivityBlock],
        items: list[SourceItem],
        narrator=None,
    ) -> list[TimeEntry]:
        segments = self.build_segments(blocks, items)
        self.link_orphans(segments, items)
        classified = self.merge(self.classify_segments(segments))
        # Drop the scraps that are left after merging.
        classified = [
            (s, c) for s, c in classified if s.minutes >= min(1.0, self.minimum / 2)
        ]
        self.apply_rounding(classified)

        entries: list[TimeEntry] = []
        for segment, classification in classified:
            entry = TimeEntry(
                start=segment.start,
                end=segment.end,
                project=classification.project or self.default_project,
                client=classification.client,
                code=classification.code,
                billable=classification.billable,
                confidence=self.score(segment, classification),
                evidence=sorted(segment.evidence, key=lambda e: e.start),
                fingerprint=self.fingerprint(segment, classification),
            )
            entry.narrative = narrator(entry) if narrator else ""
            entries.append(entry)
        return entries
