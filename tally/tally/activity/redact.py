"""Privacy filter applied before anything touches the database.

The rule is deliberate: a window title is only stored if it survives every
pattern in ``redact_title_patterns``. When it does not, the app name is kept
(so the time is still accounted for) but the title is replaced with a marker.
"""

from __future__ import annotations

import re
from dataclasses import replace

from ..models import ActivitySample

REDACTED = "[private]"


class Redactor:
    def __init__(self, title_patterns: list[str], ignore_executables: list[str]):
        self._patterns = [re.compile(p) for p in title_patterns]
        self._ignore = {e.lower() for e in ignore_executables}

    def should_drop(self, sample: ActivitySample) -> bool:
        return sample.exe.lower() in self._ignore

    def apply(self, sample: ActivitySample) -> ActivitySample:
        haystacks = [sample.window_title, sample.document or "", sample.url or ""]
        if any(p.search(h) for p in self._patterns for h in haystacks if h):
            return replace(sample, window_title=REDACTED, document=None, url=None)
        return sample
