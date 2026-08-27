from datetime import datetime, timedelta, timezone

import pytest

from tally.models import ActivityBlock, SourceItem, SourceKind
from tally.suggest.classifier import Classifier
from tally.suggest.matcher import Matcher, merge_intervals, subtract
from tally.suggest.narrative import template_narrative

T0 = datetime(2026, 8, 27, 9, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


RULES = {
    "rules": [
        {
            "name": "Acme",
            "domains": ["acme.org"],
            "project": "Acme programme",
            "client": "Acme",
            "code": "ACME-1",
        },
        {
            "name": "Finance",
            "any": [{"document": "(?i)budget"}, {"subject": "(?i)budget"}],
            "project": "Finance",
            "client": "Internal",
            "code": "FIN-1",
            "billable": False,
        },
    ],
    "default": {"project": "Unassigned"},
}


@pytest.fixture
def matcher():
    return Matcher(Classifier(RULES), rounding_minutes=6, minimum_entry_minutes=6,
                   merge_gap_minutes=10)


def block(start_min, end_min, exe="winword.exe", app="Word", doc="Report.docx"):
    return ActivityBlock(
        start=at(start_min), end=at(end_min), app=app, exe=exe,
        title=f"{doc} - {app}", document=doc,
    )


def email(minute, subject="Hello", to=("someone@acme.org",), ext="m1"):
    return SourceItem(
        kind=SourceKind.EMAIL, external_id=ext, start=at(minute), end=at(minute),
        subject=subject, participants=list(to),
    )


def meeting(start_min, end_min, subject="Standup", ext="e1", attendees=("a@acme.org",)):
    return SourceItem(
        kind=SourceKind.MEETING, external_id=ext, start=at(start_min), end=at(end_min),
        subject=subject, participants=list(attendees),
    )


# --------------------------------------------------------------- interval maths


def test_subtract_removes_a_hole_from_the_middle():
    assert subtract((at(0), at(60)), [(at(20), at(30))]) == [
        (at(0), at(20)),
        (at(30), at(60)),
    ]


def test_subtract_handles_full_and_partial_overlap():
    assert subtract((at(0), at(60)), [(at(0), at(60))]) == []
    assert subtract((at(0), at(60)), [(at(50), at(90))]) == [(at(0), at(50))]
    assert subtract((at(0), at(60)), [(at(90), at(120))]) == [(at(0), at(60))]


def test_merge_intervals_joins_touching_spans():
    assert merge_intervals([(at(0), at(30)), (at(30), at(45)), (at(60), at(70))]) == [
        (at(0), at(45)),
        (at(60), at(70)),
    ]


# ------------------------------------------------------------------- behaviour


def test_meeting_wins_over_concurrent_activity(matcher):
    """Note-taking during a meeting must not bill twice for the same hour."""
    entries = matcher.build([block(0, 60)], [meeting(0, 60)])
    total = sum(e.hours for e in entries)
    assert total == pytest.approx(1.0, abs=0.11)
    for earlier, later in zip(entries, entries[1:]):
        assert earlier.end <= later.start


def test_entries_never_overlap_after_rounding(matcher):
    entries = matcher.build(
        [block(0, 8), block(9, 16, exe="excel.exe", app="Excel", doc="Budget.xlsx")],
        [],
    )
    for earlier, later in zip(entries, entries[1:]):
        assert earlier.end <= later.start


def test_email_inside_an_activity_block_is_evidence_not_a_new_entry(matcher):
    entries = matcher.build([block(0, 60)], [email(30, subject="Report draft")])
    assert len(entries) == 1
    kinds = {e.kind for e in entries[0].evidence}
    assert kinds == {SourceKind.ACTIVITY, SourceKind.EMAIL}


def test_email_with_no_activity_creates_inferred_drafting_time(matcher):
    """Time spent writing a message counts even when tracking missed it."""
    entries = matcher.build([], [email(30, subject="Budget query", to=["fin@internal.org"])])
    assert len(entries) == 1
    entry = entries[0]
    assert entry.end >= at(30)
    assert entry.start < at(30)
    assert entry.project == "Finance"


def test_inferred_drafting_time_does_not_reach_back_into_earlier_work(matcher):
    """The inferred window is clipped so it cannot double-count."""
    entries = matcher.build([block(0, 28)], [email(30, subject="Budget query")])
    for earlier, later in zip(entries, entries[1:]):
        assert earlier.end <= later.start


def test_classification_comes_from_the_participants(matcher):
    entries = matcher.build([], [meeting(0, 30, attendees=["jo@acme.org"])])
    assert entries[0].client == "Acme"
    assert entries[0].code == "ACME-1"


def test_non_billable_rule_is_respected(matcher):
    entries = matcher.build([block(0, 30, doc="Q3 budget.xlsx")], [])
    assert entries[0].billable is False
    assert entries[0].project == "Finance"


def test_adjacent_same_project_blocks_merge_into_one_entry(matcher):
    entries = matcher.build([block(0, 30, doc="Q3 budget.xlsx"),
                             block(35, 60, doc="Q3 budget.xlsx")], [])
    assert len(entries) == 1
    assert entries[0].start == at(0)


def test_different_projects_do_not_merge(matcher):
    entries = matcher.build(
        [block(0, 30, doc="Q3 budget.xlsx"), block(31, 60, doc="Report.docx")], []
    )
    assert len(entries) == 2


def test_back_to_back_meetings_stay_separate(matcher):
    """Two meetings on one matter are still two things a reviewer must see."""
    entries = matcher.build(
        [], [meeting(0, 30, subject="Kickoff", ext="a"),
             meeting(30, 60, subject="Review", ext="b")]
    )
    assert len(entries) == 2


def test_rounding_lifts_a_short_entry_to_the_minimum(matcher):
    entries = matcher.build([block(0, 2)], [])
    assert entries[0].duration == timedelta(minutes=6)


def test_rounding_is_always_up_to_the_increment(matcher):
    entries = matcher.build([block(0, 13)], [])
    assert entries[0].duration == timedelta(minutes=18)


def test_quarter_hour_rounding():
    m = Matcher(Classifier(RULES), rounding_minutes=15, minimum_entry_minutes=15)
    entries = m.build([block(0, 20)], [])
    assert entries[0].duration == timedelta(minutes=30)


def test_confidence_ranks_meetings_above_bare_activity(matcher):
    meeting_entry = matcher.build([], [meeting(0, 60)])[0]
    activity_entry = matcher.build([block(120, 180, doc="Notes.docx")], [])[0]
    assert meeting_entry.confidence > activity_entry.confidence


def test_unmatched_work_is_flagged_with_low_confidence(matcher):
    entry = matcher.build([block(0, 60, doc="Notes.docx")], [])[0]
    assert entry.project == "Unassigned"
    assert entry.confidence < 0.5


def test_fingerprint_is_stable_across_rebuilds(matcher):
    args = ([block(0, 30, doc="Q3 budget.xlsx")], [email(10, subject="Budget")])
    first = matcher.build(*args)
    second = matcher.build(
        [block(0, 30, doc="Q3 budget.xlsx")], [email(10, subject="Budget")]
    )
    assert [e.fingerprint for e in first] == [e.fingerprint for e in second]


def test_fingerprint_differs_between_projects(matcher):
    a = matcher.build([block(0, 30, doc="Q3 budget.xlsx")], [])[0]
    b = matcher.build([block(0, 30, doc="Notes.docx")], [])[0]
    assert a.fingerprint != b.fingerprint


def test_narratives_are_generated_for_every_entry(matcher):
    entries = matcher.build(
        [block(0, 60)], [meeting(120, 180, subject="Acme review")],
        narrator=lambda e: template_narrative(e),
    )
    assert all(e.narrative for e in entries)


def test_a_full_day_is_reconstructed_coherently(matcher):
    """End to end: meetings, documents and mail over a working morning."""
    blocks = [
        block(0, 45, doc="Q3 budget.xlsx", exe="excel.exe", app="Excel"),
        block(50, 110, exe="outlook.exe", app="Outlook", doc=None),
        block(180, 240, doc="Report.docx"),
    ]
    items = [
        meeting(120, 180, subject="Acme progress call", attendees=["jo@acme.org"]),
        email(60, subject="RE: Acme timeline", to=["jo@acme.org"], ext="m1"),
        email(95, subject="Budget sign-off", to=["fin@internal.org"], ext="m2"),
    ]
    entries = matcher.build(blocks, items, narrator=template_narrative)

    assert entries == sorted(entries, key=lambda e: e.start)
    for earlier, later in zip(entries, entries[1:]):
        assert earlier.end <= later.start
    assert all(e.narrative for e in entries)
    assert any(e.client == "Acme" for e in entries)
    assert sum(e.hours for e in entries) < 4.5  # never more than the elapsed time


# ------------------------------------------------- linking orphaned documents


def test_orphan_document_inherits_context_from_a_related_email(matcher):
    """Work on a file nobody wrote a rule for, next to mail that names it."""
    entries = matcher.build(
        [block(0, 50, doc="Acme roadmap.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
    )
    document_entry = next(e for e in entries if any(
        ev.kind is SourceKind.ACTIVITY for ev in e.evidence))
    assert document_entry.client == "Acme"
    assert any("Related:" in ev.label for ev in document_entry.evidence)


def test_a_linked_entry_explains_itself(matcher):
    entries = matcher.build(
        [block(0, 50, doc="Acme roadmap.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
    )
    related = [ev for e in entries for ev in e.evidence if "Related:" in ev.label]
    assert related
    assert "shares" in related[0].detail


def test_linked_entries_rank_below_directly_attributed_ones(matcher):
    linked = matcher.build(
        [block(0, 50, doc="Acme roadmap.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
    )[0]
    direct = matcher.build([], [meeting(0, 50, attendees=["jo@acme.org"])])[0]
    assert linked.confidence < direct.confidence


def test_unrelated_documents_are_not_linked(matcher):
    entries = matcher.build(
        [block(0, 50, doc="Personal reading list.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
    )
    document_entry = entries[0]
    assert document_entry.project == "Unassigned"
    assert not any("Related:" in ev.label for ev in document_entry.evidence)


def test_linking_does_not_touch_segments_that_already_have_evidence(matcher):
    """A block with its own email keeps that attribution, not a linked one."""
    entries = matcher.build(
        [block(0, 60, doc="Acme roadmap.docx")],
        [email(30, subject="Q3 budget", to=["fin@internal.org"], ext="m1")],
    )
    assert entries[0].project == "Finance"
    assert not any("Related:" in ev.label for ev in entries[0].evidence)


def test_linking_can_be_turned_off():
    m = Matcher(Classifier(RULES), link_documents=False)
    entries = m.build(
        [block(0, 50, doc="Acme roadmap.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
    )
    assert entries[0].project == "Unassigned"


def test_linking_never_creates_overlapping_entries(matcher):
    entries = matcher.build(
        [block(0, 50, doc="Acme roadmap.docx"), block(55, 90, doc="Acme roadmap.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
    )
    for earlier, later in zip(entries, entries[1:]):
        assert earlier.end <= later.start


def test_a_meeting_is_never_merged_with_adjacent_work(matcher):
    """A meeting must stay its own line, not absorb the work either side."""
    entries = matcher.build(
        [block(65, 120, doc="Acme roadmap.docx")],
        [meeting(0, 60, subject="Acme review", attendees=["jo@acme.org"], ext="e1"),
         email(125, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m1")],
    )
    meeting_entries = [e for e in entries
                       if any(ev.kind is SourceKind.MEETING and not ev.inferred
                              for ev in e.evidence)]
    assert len(meeting_entries) == 1
    assert meeting_entries[0].duration == timedelta(minutes=60)


def test_inferred_evidence_stays_out_of_the_narrative(matcher):
    entries = matcher.build(
        [block(0, 50, doc="Acme roadmap.docx")],
        [email(120, subject="Acme roadmap sign-off", to=["jo@acme.org"], ext="m9")],
        narrator=template_narrative,
    )
    document_entry = entries[0]
    assert "Related:" not in document_entry.narrative
    assert "Acme roadmap.docx" in document_entry.narrative
    # ...but the reasoning is still recorded for the review screen.
    assert any(ev.inferred for ev in document_entry.evidence)


def test_evidence_survives_a_round_trip_through_json():
    from tally.models import Evidence

    original = Evidence(kind=SourceKind.EMAIL, label="Related: x", start=at(0),
                        end=at(0), detail="shares 'acme'", ref="m1", inferred=True)
    assert Evidence.from_dict(original.to_dict()) == original
