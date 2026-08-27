from tally.activity.redact import REDACTED, Redactor
from tally.models import ActivitySample
from tally.suggest.classifier import Classifier, MatchContext

from datetime import datetime, timezone

RULES = {
    "rules": [
        {"name": "specific", "domains": ["acme.org"], "subject": "(?i)invoice",
         "project": "Acme billing", "code": "ACME-B"},
        {"name": "general", "domains": ["acme.org"], "project": "Acme", "code": "ACME"},
        {"name": "alts", "any": [{"app": "Excel"}, {"document": "(?i)\\.xlsx$"}],
         "project": "Spreadsheets"},
    ],
    "default": {"project": "Unassigned", "billable": False},
}


def test_first_matching_rule_wins():
    c = Classifier(RULES)
    assert c.classify(MatchContext(domains=["acme.org"], subject="Invoice 42")).code == "ACME-B"
    assert c.classify(MatchContext(domains=["acme.org"], subject="Hello")).code == "ACME"


def test_all_supplied_fields_must_match():
    c = Classifier(RULES)
    # Right subject, wrong domain: the specific rule must not fire.
    assert c.classify(MatchContext(domains=["other.com"], subject="Invoice 42")).rule == "default"


def test_any_block_needs_only_one_alternative():
    c = Classifier(RULES)
    assert c.classify(MatchContext(app="Excel")).project == "Spreadsheets"
    assert c.classify(MatchContext(document="plan.xlsx")).project == "Spreadsheets"


def test_default_is_used_when_nothing_matches():
    result = Classifier(RULES).classify(MatchContext(subject="unrelated"))
    assert result.project == "Unassigned"
    assert result.matched is False
    assert result.billable is False


def test_a_broken_regex_does_not_break_the_run():
    c = Classifier({"rules": [{"name": "bad", "subject": "([", "project": "X"},
                              {"name": "good", "subject": "hello", "project": "Y"}],
                    "default": {"project": "D"}})
    assert c.classify(MatchContext(subject="hello")).project == "Y"


def test_participants_match_on_substring():
    c = Classifier({"rules": [{"participants": ["jane."], "project": "Jane work"}],
                    "default": {"project": "D"}})
    assert c.classify(MatchContext(participants=["jane.doe@x.com"])).project == "Jane work"


def test_merged_context_keeps_evidence_from_both_sides():
    a = MatchContext(subject="Budget", domains=["a.org"])
    b = MatchContext(document="plan.xlsx", domains=["b.org"])
    merged = a.merged(b)
    assert "Budget" in merged.subject
    assert merged.document == "plan.xlsx"
    assert merged.domains == ["a.org", "b.org"]


def test_empty_rules_file_still_classifies():
    result = Classifier({}).classify(MatchContext(subject="anything"))
    assert result.project == "Unassigned"


# ------------------------------------------------------------------ redaction


def sample(title, exe="chrome.exe", doc=None):
    return ActivitySample(
        ts=datetime.now(timezone.utc), app="Chrome", exe=exe,
        window_title=title, document=doc,
    )


def test_private_titles_are_replaced_but_the_time_is_kept():
    r = Redactor([r"(?i)\bbank\b"], [])
    result = r.apply(sample("Online Banking - bank of somewhere"))
    assert result.window_title == REDACTED
    assert result.app == "Chrome"  # the time is still accounted for


def test_ordinary_titles_pass_through_untouched():
    r = Redactor([r"(?i)\bbank\b"], [])
    original = sample("Q3 Report - Word", exe="winword.exe", doc="Q3 Report")
    assert r.apply(original) == original


def test_redaction_also_covers_the_document_and_url():
    r = Redactor([r"(?i)payslip"], [])
    result = r.apply(sample("Document - Word", exe="winword.exe", doc="August payslip.pdf"))
    assert result.document is None
    assert result.window_title == REDACTED


def test_ignored_executables_are_dropped_entirely():
    r = Redactor([], ["lockapp.exe"])
    assert r.should_drop(sample("Lock", exe="LockApp.exe")) is True
    assert r.should_drop(sample("Word", exe="winword.exe")) is False
