from datetime import datetime, timedelta, timezone

from tally.models import SourceItem, SourceKind
from tally.suggest.linker import best_link, build_idf, overlap, tokenize

T0 = datetime(2026, 8, 27, 9, 0, tzinfo=timezone.utc)


def item(subject, minute=0, kind=SourceKind.EMAIL, ext="x", people=("a@b.com",)):
    return SourceItem(kind=kind, external_id=ext, start=T0 + timedelta(minutes=minute),
                      end=T0 + timedelta(minutes=minute), subject=subject,
                      participants=list(people))


def test_tokenize_drops_filler_and_extensions():
    assert tokenize("Board pack Aug 2026.docx") == {"board", "pack"}
    assert tokenize("RE: the final report") == set()


def test_overlap_is_measured_against_the_shorter_name():
    """A short document name fully contained in a long subject is a full match."""
    assert overlap({"a", "b"}, {"a", "b", "c", "d"}) == 1.0
    assert overlap({"a", "b"}, {"a", "c", "d", "e"}) == 0.5
    assert overlap(set(), {"a"}) == 0.0


def test_document_links_to_the_email_that_names_it():
    items = [item("Board pack circulation", 60), item("Q3 budget variance", 120)]
    link = best_link("Board pack Aug 2026.docx", T0, items)
    assert link is not None
    assert link.item.subject == "Board pack circulation"
    assert "board" in link.shared


def test_a_single_distinctive_word_is_enough():
    items = [item("Acme Foundation progress call", 60, kind=SourceKind.MEETING)]
    link = best_link("Acme grant report.docx", T0, items)
    assert link is not None
    assert link.shared == {"acme"}


def test_generic_words_alone_do_not_create_a_link():
    """'report' and 'final' must not connect unrelated work."""
    items = [item("Final report for the board", 60)]
    assert best_link("Final report.docx", T0, items) is None


def test_unrelated_names_are_left_alone():
    items = [item("Board pack circulation", 60)]
    assert best_link("Strategy notes.one", T0, items) is None


def test_the_closer_item_wins_when_both_match():
    items = [
        item("Acme timeline", 5, ext="near"),
        item("Acme timeline", 500, ext="far"),
    ]
    link = best_link("Acme timeline.docx", T0, items)
    assert link.item.external_id == "near"


def test_a_match_far_outside_the_day_is_ignored():
    items = [item("Acme timeline", 60 * 20)]
    assert best_link("Acme timeline.docx", T0, items) is None


def test_rare_words_outweigh_common_ones():
    items = [
        item("Budget review", 10, ext="common-1"),
        item("Budget planning", 20, ext="common-2"),
        item("Budget Kestrel", 30, ext="rare"),
    ]
    idf = build_idf(items)
    assert idf["kestrel"] > idf["budget"]
    link = best_link("Kestrel budget.xlsx", T0, items, idf=idf)
    assert link.item.external_id == "rare"


def test_no_items_means_no_link():
    assert best_link("Anything.docx", T0, []) is None


def test_empty_name_means_no_link():
    assert best_link("", T0, [item("Board pack")]) is None
