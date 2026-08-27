"""Link unattributed document work to the matter it belongs to.

The common failure of any activity tracker is a day full of "Unassigned":
you spent fifty minutes in ``Board pack Aug 2026.docx`` and nothing in the
rules mentions that file, so the time lands nowhere useful.

But the day usually contains the answer somewhere else. That document sits
alongside an email titled "Board pack circulation", and that email *is*
attributable. So before giving up on a block, compare its document name
against the subjects of the day's mail and meetings, and where the names
clearly refer to the same thing, let the block inherit that context and be
classified by the ordinary rules.

Two guards keep this honest. A shared word must be distinctive - matching on
"report" or "final" would connect everything to everything. And the link is
recorded as its own line of evidence, so the review screen can always answer
"why is this billed to Acme?" with "because it shares a name with this email".
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import timedelta

from ..models import SourceItem

_WORD = re.compile(r"[a-z0-9]+")

# Words that carry no information about *which* matter something belongs to.
GENERIC = {
    "the", "and", "for", "with", "from", "our", "your", "this", "that", "you",
    "docx", "xlsx", "pptx", "pdf", "one", "msg", "doc", "xls", "ppt", "txt",
    "report", "notes", "note", "draft", "final", "copy", "version", "new",
    "meeting", "call", "review", "update", "updated", "discussion", "catch",
    "sync", "chat", "email", "mail", "please", "thanks", "regards", "hello",
    "week", "weekly", "monthly", "daily", "morning", "afternoon", "agenda",
    "minutes", "action", "actions", "follow", "next", "steps", "plan",
    "document", "file", "attached", "attachment", "info", "information",
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
    "nov", "dec", "monday", "tuesday", "wednesday", "thursday", "friday",
}

# How similar two names must be before they are treated as the same matter.
MIN_OVERLAP = 0.25
# Beyond this distance in time, a shared name is more likely coincidence.
MAX_DISTANCE = timedelta(hours=10)


def tokenize(text: str) -> set[str]:
    """Significant words only: lowercase, no short words, no filler."""
    return {
        word
        for word in _WORD.findall((text or "").lower())
        if len(word) >= 3 and word not in GENERIC and not word.isdigit()
    }


@dataclass
class Link:
    item: SourceItem
    score: float
    shared: set[str]

    def reason(self) -> str:
        words = ", ".join(sorted(self.shared))
        return f"shares '{words}' with this item"


def overlap(a: set[str], b: set[str]) -> float:
    """Overlap coefficient - fairer than Jaccard when one name is much longer."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def build_idf(items: list[SourceItem]) -> dict[str, float]:
    """Rarity weighting across the day's subjects.

    A word appearing in every subject ("budget" for an accountant) says less
    than one appearing twice, so shared words are weighted by how rare they
    are within this particular day.
    """
    total = max(len(items), 1)
    counts: dict[str, int] = {}
    for item in items:
        for token in tokenize(item.subject):
            counts[token] = counts.get(token, 0) + 1
    return {
        token: math.log((total + 1) / (count + 1)) + 1.0
        for token, count in counts.items()
    }


def best_link(
    name: str,
    at,
    items: list[SourceItem],
    *,
    idf: dict[str, float] | None = None,
    min_overlap: float = MIN_OVERLAP,
) -> Link | None:
    """Find the day's item whose subject best describes ``name``."""
    tokens = tokenize(name)
    if not tokens:
        return None
    idf = idf if idf is not None else build_idf(items)

    best: Link | None = None
    for item in items:
        subject_tokens = tokenize(item.subject)
        shared = tokens & subject_tokens
        if not shared:
            continue
        ratio = overlap(tokens, subject_tokens)
        if ratio < min_overlap:
            continue

        distance = abs(item.start - at)
        if distance > MAX_DISTANCE:
            continue

        # Rarity of the shared words, then a mild preference for items that
        # happened near the work in question.
        weight = sum(idf.get(token, 1.0) for token in shared)
        proximity = 1.0 - (distance / MAX_DISTANCE) * 0.3
        score = ratio * weight * proximity

        if best is None or score > best.score:
            best = Link(item=item, score=score, shared=shared)
    return best
