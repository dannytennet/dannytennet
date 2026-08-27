"""Rule-based project/client attribution.

Rules live in ``rules.yaml`` and are evaluated in order - first match wins, so
specific rules go at the top. Every field in a rule is optional and all the
fields you do supply must match, with an ``any:`` block available when you
want alternatives.

Keeping this deterministic and file-driven matters more than it might look:
the answer to "why did it bill that to Acme?" has to be a line you can point
at, not a model's opinion.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class MatchContext:
    """Everything a rule may be tested against."""

    subject: str = ""
    title: str = ""
    document: str = ""
    url: str = ""
    app: str = ""
    participants: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)

    def merged(self, other: "MatchContext") -> "MatchContext":
        """Combine evidence from several sources into one context."""
        return MatchContext(
            subject=" | ".join(x for x in (self.subject, other.subject) if x),
            title=" | ".join(x for x in (self.title, other.title) if x),
            document=" | ".join(x for x in (self.document, other.document) if x),
            url=" | ".join(x for x in (self.url, other.url) if x),
            app=self.app or other.app,
            participants=list(dict.fromkeys(self.participants + other.participants)),
            domains=list(dict.fromkeys(self.domains + other.domains)),
            categories=list(dict.fromkeys(self.categories + other.categories)),
        )


@dataclass
class Classification:
    project: str
    client: str = ""
    code: str = ""
    billable: bool = True
    rule: str = ""
    matched: bool = False


# Rule keys that are matched as a regex against a single string.
_REGEX_FIELDS = ("subject", "title", "document", "url")
# Rule keys matched against a list, case-insensitively.
_LIST_FIELDS = {
    "domains": "domains",
    "participants": "participants",
    "categories": "categories",
}


class Classifier:
    def __init__(self, rules: dict[str, Any] | None = None):
        rules = rules or {}
        self.rules: list[dict[str, Any]] = rules.get("rules", []) or []
        self.default: dict[str, Any] = rules.get("default", {}) or {}
        self.app_names: dict[str, str] = rules.get("app_names", {}) or {}
        self._compiled: dict[str, re.Pattern] = {}

    @classmethod
    def from_file(cls, path: Path | str) -> "Classifier":
        path = Path(path)
        if not path.exists():
            return cls({})
        with path.open("r", encoding="utf-8") as fh:
            return cls(yaml.safe_load(fh) or {})

    # ---------------------------------------------------------------- helpers

    def _regex(self, pattern: str) -> re.Pattern:
        compiled = self._compiled.get(pattern)
        if compiled is None:
            compiled = re.compile(pattern)
            self._compiled[pattern] = compiled
        return compiled

    def _condition_matches(self, cond: dict[str, Any], ctx: MatchContext) -> bool:
        """All supplied fields in one condition must match."""
        checked = False

        for key in _REGEX_FIELDS:
            pattern = cond.get(key)
            if pattern is None:
                continue
            checked = True
            if not self._regex(str(pattern)).search(getattr(ctx, key) or ""):
                return False

        for key, attr in _LIST_FIELDS.items():
            wanted = cond.get(key)
            if wanted is None:
                continue
            checked = True
            wanted_l = {str(w).lower() for w in wanted}
            have = [str(v).lower() for v in getattr(ctx, attr)]
            if key == "participants":
                # Substring match: "jane@" or a full address both work.
                if not any(w in h for w in wanted_l for h in have):
                    return False
            else:
                if not (wanted_l & set(have)):
                    return False

        app = cond.get("app")
        if app is not None:
            checked = True
            if str(app).lower() != (ctx.app or "").lower():
                return False

        return checked

    def _rule_matches(self, rule: dict[str, Any], ctx: MatchContext) -> bool:
        alternatives = rule.get("any")
        # Top-level fields (excluding bookkeeping keys) form a required condition.
        base = {
            k: v
            for k, v in rule.items()
            if k not in ("name", "any", "project", "client", "code", "billable")
        }
        if base and not self._condition_matches(base, ctx):
            return False
        if alternatives:
            if not any(self._condition_matches(alt, ctx) for alt in alternatives):
                return False
            return True
        return bool(base)

    # ----------------------------------------------------------------- public

    def classify(self, ctx: MatchContext) -> Classification:
        for rule in self.rules:
            try:
                if self._rule_matches(rule, ctx):
                    return Classification(
                        project=rule.get("project", "Unassigned"),
                        client=rule.get("client", ""),
                        code=rule.get("code", ""),
                        billable=bool(rule.get("billable", True)),
                        rule=rule.get("name", ""),
                        matched=True,
                    )
            except re.error:
                # A malformed pattern in one rule should not break the run.
                continue
        return Classification(
            project=self.default.get("project", "Unassigned"),
            client=self.default.get("client", ""),
            code=self.default.get("code", ""),
            billable=bool(self.default.get("billable", True)),
            rule="default",
            matched=False,
        )

    def friendly_app(self, exe: str) -> str:
        return self.app_names.get(exe.lower(), exe)
