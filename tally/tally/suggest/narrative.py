"""Writing the description line for an entry.

Two modes. ``template`` builds the sentence from the evidence with no network
call - deterministic, instant, and good enough that most entries never need
editing. ``llm`` sends a short evidence summary to Claude for a more natural
line, and falls back to the template silently if anything goes wrong; an
entry with no description is worse than a blunt one.

The LLM only ever sees the summary this module builds - subjects, attendee
names and document titles. Message bodies never leave the machine.
"""

from __future__ import annotations

import re
from collections import Counter

from ..models import Evidence, SourceKind, TimeEntry

_NOISE = re.compile(r"^\s*((re|fw|fwd|aw|tr)\s*:\s*)+", re.IGNORECASE)


def clean_subject(subject: str) -> str:
    """Strip the reply/forward prefixes that would otherwise dominate."""
    return _NOISE.sub("", subject or "").strip()


def _people(evidence: list[Evidence]) -> str:
    names = [e.detail for e in evidence if e.detail and e.kind is not SourceKind.ACTIVITY]
    return names[0] if names else ""


def template_narrative(entry: TimeEntry, max_words: int = 30) -> str:
    # Inferred evidence says why the entry is attributed the way it is; it is
    # not a description of work done in this slot, so it stays out of the text.
    direct = [e for e in entry.evidence if not e.inferred]
    meetings = [e for e in direct if e.kind is SourceKind.MEETING]
    emails = [e for e in direct if e.kind is SourceKind.EMAIL]
    activity = [e for e in direct if e.kind is SourceKind.ACTIVITY]

    parts: list[str] = []

    if meetings:
        subject = clean_subject(meetings[0].label)
        who = meetings[0].detail
        parts.append(f"Meeting: {subject}" + (f" (with {who})" if who else ""))

    if emails:
        subjects = [clean_subject(e.label.removeprefix("Sent: ")) for e in emails]
        unique = list(dict.fromkeys(s for s in subjects if s))
        who = _people(emails)
        if len(unique) == 1:
            parts.append(
                f"Correspondence re {unique[0]}" + (f" with {who}" if who else "")
            )
        elif unique:
            lead = unique[0]
            parts.append(
                f"Correspondence re {lead} and {len(unique) - 1} other "
                f"{'matter' if len(unique) == 2 else 'matters'}"
            )

    if activity and not meetings:
        documents = [
            e.label.split(": ", 1)[1]
            for e in activity
            if ": " in e.label
        ]
        apps = [e.label.split(":", 1)[0] for e in activity]
        if documents:
            top_doc = Counter(documents).most_common(1)[0][0]
            top_app = Counter(apps).most_common(1)[0][0]
            verb = "Reviewing" if top_app in ("Acrobat", "Acrobat Reader", "Edge") else "Working on"
            parts.append(f"{verb} {top_doc} ({top_app})")
        elif apps:
            parts.append(f"Working in {Counter(apps).most_common(1)[0][0]}")

    if not parts:
        parts.append(entry.project)

    text = "; ".join(parts)
    words = text.split()
    if len(words) > max_words:
        text = " ".join(words[:max_words]).rstrip(",;") + "..."
    return text


def evidence_summary(entry: TimeEntry) -> str:
    """Compact, human-readable input for the LLM mode."""
    lines = [
        f"Duration: {entry.hours:.2f} hours "
        f"({entry.start.astimezone():%H:%M}-{entry.end.astimezone():%H:%M})",
        f"Project: {entry.project}" + (f" / {entry.client}" if entry.client else ""),
        "Evidence:",
    ]
    for e in entry.evidence:
        if e.inferred:
            continue
        lines.append(f"- [{e.kind.value}] {e.label}" + (f" ({e.detail})" if e.detail else ""))
    return "\n".join(lines)


class Narrator:
    """Callable that turns an entry into a description."""

    def __init__(self, mode: str = "template", model: str = "claude-sonnet-5",
                 api_key: str = "", max_words: int = 30):
        self.mode = mode
        self.model = model
        self.api_key = api_key
        self.max_words = max_words
        self._client = None

    def _llm_client(self):
        if self._client is None:
            import os

            from anthropic import Anthropic  # imported lazily: optional dependency

            self._client = Anthropic(api_key=self.api_key or os.environ.get("ANTHROPIC_API_KEY"))
        return self._client

    def __call__(self, entry: TimeEntry) -> str:
        fallback = template_narrative(entry, self.max_words)
        if self.mode != "llm":
            return fallback
        try:
            client = self._llm_client()
            message = client.messages.create(
                model=self.model,
                max_tokens=150,
                system=(
                    "You write timesheet narratives for a professional services "
                    "timesheet. Given the evidence, write ONE line of at most "
                    f"{self.max_words} words describing the work in the past tense, "
                    "in plain professional English. State only what the evidence "
                    "supports. No preamble, no quotes, no trailing full stop."
                ),
                messages=[{"role": "user", "content": evidence_summary(entry)}],
            )
            text = "".join(
                block.text for block in message.content if getattr(block, "type", "") == "text"
            ).strip()
            return text or fallback
        except Exception:
            # Never let a description block the day's review.
            return fallback
