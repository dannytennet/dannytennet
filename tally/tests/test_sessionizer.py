from datetime import datetime, timedelta, timezone

from tally.activity.sessionizer import (
    activity_key,
    coverage,
    merge_adjacent,
    sessionize,
)
from tally.models import ActivitySample

T0 = datetime(2026, 8, 27, 9, 0, tzinfo=timezone.utc)


def sample(offset_seconds, exe="winword.exe", doc="Report.docx", idle=0.0, title=None):
    return ActivitySample(
        ts=T0 + timedelta(seconds=offset_seconds),
        app=exe.split(".")[0].title(),
        exe=exe,
        window_title=title if title is not None else f"{doc} - Word",
        document=doc,
        idle_seconds=idle,
    )


def test_empty_input():
    assert sessionize([]) == []


def test_contiguous_samples_become_one_block():
    samples = [sample(i * 15) for i in range(20)]  # 5 minutes of work
    blocks = sessionize(samples)
    assert len(blocks) == 1
    # 19 intervals of 15s plus one trailing poll interval = 300s.
    assert blocks[0].duration == timedelta(seconds=300)
    assert blocks[0].sample_count == 20


def test_trailing_poll_interval_is_counted():
    """A single sample still represents one poll's worth of time."""
    blocks = sessionize([sample(0)], min_block_seconds=1, poll_seconds=15)
    assert blocks[0].duration == timedelta(seconds=15)


def test_switching_document_splits_the_block():
    samples = [sample(i * 15) for i in range(8)]
    samples += [sample(120 + i * 15, doc="Budget.xlsx", exe="excel.exe") for i in range(8)]
    blocks = sessionize(samples)
    assert len(blocks) == 2
    assert blocks[0].document == "Report.docx"
    assert blocks[1].document == "Budget.xlsx"


def test_long_gap_splits_the_block():
    samples = [sample(i * 15) for i in range(5)]
    samples += [sample(600 + i * 15) for i in range(5)]  # 9 minute hole
    blocks = sessionize(samples, gap_tolerance_seconds=90)
    assert len(blocks) == 2


def test_idle_samples_end_the_block_and_are_not_billed():
    samples = [sample(i * 15) for i in range(8)]
    samples += [sample(120 + i * 15, idle=600) for i in range(20)]  # away from desk
    samples += [sample(500 + i * 15) for i in range(8)]
    blocks = sessionize(samples, idle_threshold_seconds=300)
    assert len(blocks) == 2
    total = sum((b.duration for b in blocks), timedelta())
    # The five minutes of idle time must not appear anywhere.
    assert total < timedelta(minutes=6)


def test_short_blocks_are_discarded_as_noise():
    samples = [sample(0), sample(15)]  # 30s of alt-tabbing
    assert sessionize(samples, min_block_seconds=60) == []


def test_merge_adjacent_rejoins_a_brief_detour():
    """A quick Teams reply mid-document is one stretch of work, not three."""
    work = [sample(i * 15) for i in range(8)]
    chat = [sample(120 + i * 15, exe="teams.exe", doc=None, title="Chat - Teams")
            for i in range(4)]
    more_work = [sample(195 + i * 15) for i in range(8)]
    blocks = sessionize(work + chat + more_work, min_block_seconds=1)
    assert len(blocks) == 3

    merged = merge_adjacent(blocks, max_gap_seconds=300, absorb_seconds=120)
    assert [b.document for b in merged] == ["Report.docx"]


def test_merge_adjacent_keeps_a_long_interruption():
    """Half an hour in another app is real work and stays separate."""
    work = [sample(i * 15) for i in range(8)]
    other = [sample(120 + i * 15, exe="excel.exe", doc="Budget.xlsx")
             for i in range(40)]
    more_work = [sample(750 + i * 15) for i in range(8)]
    merged = merge_adjacent(
        sessionize(work + other + more_work, min_block_seconds=1),
        max_gap_seconds=300,
        absorb_seconds=120,
    )
    assert [b.document for b in merged] == ["Report.docx", "Budget.xlsx", "Report.docx"]


def test_merged_blocks_never_overlap():
    work = [sample(i * 15) for i in range(8)]
    chat = [sample(120, exe="teams.exe", doc=None, title="Chat - Teams")]
    more_work = [sample(150 + i * 15) for i in range(8)]
    merged = merge_adjacent(sessionize(work + chat + more_work, min_block_seconds=1))
    for earlier, later in zip(merged, merged[1:]):
        assert earlier.end <= later.start


def test_activity_key_prefers_document_over_title():
    a = ActivitySample(ts=T0, app="Word", exe="winword.exe",
                       window_title="Report.docx - Page 1", document="Report.docx")
    b = ActivitySample(ts=T0, app="Word", exe="winword.exe",
                       window_title="Report.docx - Page 7", document="Report.docx")
    assert activity_key(a) == activity_key(b)


def test_coverage_counts_overlaps_once():
    blocks = sessionize([sample(i * 15) for i in range(20)])
    assert coverage(blocks) == timedelta(seconds=300)
