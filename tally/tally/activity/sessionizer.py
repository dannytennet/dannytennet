"""Turn a stream of foreground-window samples into usable work blocks.

This is the step that makes raw polling data legible. Samples arrive every
``poll_seconds``; on their own they are thousands of near-identical rows. A
block is a run of samples that share an activity key (app plus document),
uninterrupted by a long gap or by the user going idle.

Pure functions, no I/O - this is the part with the fiddly edge cases, so it
carries the unit tests.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from ..models import ActivityBlock, ActivitySample


def activity_key(sample: ActivitySample) -> tuple[str, str]:
    """What counts as 'the same piece of work'.

    Document identity beats window title, because a title changes as you type
    (page numbers, unsaved markers) while the document does not.
    """
    detail = sample.document or sample.url or sample.window_title
    return (sample.exe.lower(), (detail or "").lower())


def sessionize(
    samples: list[ActivitySample],
    *,
    poll_seconds: int = 15,
    gap_tolerance_seconds: int = 90,
    min_block_seconds: int = 60,
    idle_threshold_seconds: int = 300,
) -> list[ActivityBlock]:
    """Collapse ``samples`` into blocks, dropping idle time and noise."""
    if not samples:
        return []

    ordered = sorted(samples, key=lambda s: s.ts)
    gap = timedelta(seconds=gap_tolerance_seconds)
    poll = timedelta(seconds=poll_seconds)

    runs: list[list[ActivitySample]] = []
    current: list[ActivitySample] = []

    for sample in ordered:
        # Idle samples never join a block; they end whatever was running.
        if sample.idle_seconds >= idle_threshold_seconds:
            if current:
                runs.append(current)
                current = []
            continue

        if not current:
            current = [sample]
            continue

        previous = current[-1]
        same_work = activity_key(previous) == activity_key(sample)
        close_enough = sample.ts - previous.ts <= gap
        if same_work and close_enough:
            current.append(sample)
        else:
            runs.append(current)
            current = [sample]

    if current:
        runs.append(current)

    blocks: list[ActivityBlock] = []
    for run in runs:
        first, last = run[0], run[-1]
        # The final sample represents work up to the next poll, so extend by
        # one interval. Without this every block is short by poll_seconds.
        end = last.ts + poll
        duration = (end - first.ts).total_seconds()
        if duration < min_block_seconds:
            continue
        titles = [s.window_title for s in run if s.window_title]
        most_common = Counter(titles).most_common(1)
        blocks.append(
            ActivityBlock(
                start=first.ts,
                end=end,
                app=first.app,
                exe=first.exe,
                title=most_common[0][0] if most_common else "",
                document=next((s.document for s in run if s.document), None),
                url=next((s.url for s in run if s.url), None),
                sample_count=len(run),
                titles=sorted(set(titles)),
            )
        )
    return blocks


def merge_adjacent(
    blocks: list[ActivityBlock],
    *,
    max_gap_seconds: int = 300,
    absorb_seconds: int = 120,
) -> list[ActivityBlock]:
    """Rejoin blocks split by a brief detour.

    Answering a chat mid-document produces document / chat / document. For
    timesheet purposes that is one stretch of work on the document, so a short
    interruption is absorbed into the surrounding work rather than becoming an
    entry of its own - at six-minute rounding, a ninety-second detour would
    otherwise bill as a tenth of an hour against a different project.

    ``absorb_seconds`` bounds how long an interruption may be before it is
    treated as real work. The look-back is deliberately one block deep and
    always removes the block it absorbs, so the output can never overlap.
    """
    if not blocks:
        return []

    ordered = sorted(blocks, key=lambda b: b.start)
    max_gap = timedelta(seconds=max_gap_seconds)
    absorb = timedelta(seconds=absorb_seconds)

    def key(b: ActivityBlock) -> tuple[str, str]:
        return (b.exe.lower(), (b.document or b.url or b.title or "").lower())

    def absorb_into(target: ActivityBlock, other: ActivityBlock) -> None:
        target.end = max(target.end, other.end)
        target.sample_count += other.sample_count
        target.titles = sorted(set(target.titles) | set(other.titles))

    out: list[ActivityBlock] = [ordered[0]]
    for block in ordered[1:]:
        last = out[-1]
        if key(last) == key(block) and block.start - last.end <= max_gap:
            absorb_into(last, block)
            continue

        # One block back: a short interruption between two stretches of the
        # same work is swallowed by the work either side of it.
        if (
            len(out) >= 2
            and last.duration <= absorb
            and key(out[-2]) == key(block)
            and block.start - out[-2].end <= max_gap
        ):
            out.pop()
            absorb_into(out[-1], block)
            continue

        out.append(block)
    return out


def coverage(blocks: list[ActivityBlock]) -> timedelta:
    """Total wall-clock time covered, counting overlaps only once."""
    if not blocks:
        return timedelta(0)
    ordered = sorted(blocks, key=lambda b: b.start)
    total = timedelta(0)
    cursor_start, cursor_end = ordered[0].start, ordered[0].end
    for b in ordered[1:]:
        if b.start <= cursor_end:
            cursor_end = max(cursor_end, b.end)
        else:
            total += cursor_end - cursor_start
            cursor_start, cursor_end = b.start, b.end
    return total + (cursor_end - cursor_start)
