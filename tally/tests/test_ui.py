"""Smoke tests for the review window.

Run offscreen, so they work in CI and on a headless machine. They check the
things that would be embarrassing to get wrong: that the table is populated,
that an edit reaches the database, and that approving writes exactly once.
"""

from datetime import timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tally.config import Config  # noqa: E402
from tally.engine import TallyEngine  # noqa: E402
from tally.models import EntryStatus, SourceItem, SourceKind  # noqa: E402
from tally.storage import Store  # noqa: E402
from tally.suggest.classifier import Classifier  # noqa: E402
from tally.ui.app import COL_NARRATIVE, COL_PROJECT, ReviewWindow  # noqa: E402

from test_engine import DAY, FakeOutlook, RULES, local_at  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path):
    backend = FakeOutlook(
        mail=[SourceItem(kind=SourceKind.EMAIL, external_id="mail-1",
                         start=local_at(9, 30), end=local_at(9, 30),
                         subject="RE: Acme timeline", participants=["jo@acme.org"])],
        meetings=[SourceItem(kind=SourceKind.MEETING, external_id="mtg-1",
                             start=local_at(10), end=local_at(11),
                             subject="Acme progress call", participants=["jo@acme.org"])],
    )
    engine = TallyEngine(Config(), store=Store(tmp_path / "ui.db"),
                         backend=backend, classifier=Classifier(RULES))
    engine.sync_outlook(DAY)
    engine.suggest(DAY)
    win = ReviewWindow(engine, DAY)
    yield win
    win.close()


def test_window_lists_the_days_entries(window):
    assert window.table.rowCount() == len(window.engine.entries_for(DAY))
    assert window.table.rowCount() > 0


def test_totals_are_shown(window):
    assert "total" in window.totals_label.text()


def test_selecting_a_row_shows_its_evidence(window):
    window.table.selectRow(0)
    window.show_evidence()
    text = window.evidence.toPlainText()
    assert "What you did" in text
    assert "Acme" in text


def test_editing_the_project_is_saved_and_marks_the_entry_reviewed(window):
    window.table.item(0, COL_PROJECT).setText("Reassigned by hand")
    entry = window.engine.entries_for(DAY)[0]
    assert entry.project == "Reassigned by hand"
    assert entry.status is EntryStatus.ACCEPTED


def test_editing_the_narrative_is_saved(window):
    window.table.item(0, COL_NARRATIVE).setText("My own words")
    assert window.engine.entries_for(DAY)[0].narrative == "My own words"


def test_approving_writes_each_entry_once(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    window.approve_all()
    written = len(window.engine.backend.written)
    assert written == window.table.rowCount()

    window.approve_all()  # a second click must be a no-op
    assert len(window.engine.backend.written) == written


def test_written_entries_are_not_editable(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    window.approve_all()
    item = window.table.item(0, COL_PROJECT)
    assert not (item.flags() & Qt.ItemIsEditable)


def test_discarding_removes_the_row(window):
    before = window.table.rowCount()
    window.table.selectRow(0)
    window.reject_selected()
    assert window.table.rowCount() == before - 1


def test_changing_day_reloads_without_error(window):
    window.change_day(-1)
    assert window.table.rowCount() == 0
    window.change_day(1)
    assert window.table.rowCount() > 0


def test_evidence_panel_separates_reasoning_from_work(qapp, tmp_path):
    """A linked entry must show why it was attributed, not pretend you did it."""
    from tally.models import ActivitySample

    backend = FakeOutlook(
        mail=[SourceItem(kind=SourceKind.EMAIL, external_id="m1",
                         start=local_at(16), end=local_at(16),
                         subject="Acme roadmap sign-off",
                         participants=["jo@acme.org"])],
    )
    store = Store(tmp_path / "linked.db")
    engine = TallyEngine(Config(), store=store, backend=backend,
                         classifier=Classifier(RULES))
    start = local_at(9)
    for i in range(200):
        store.add_sample(ActivitySample(
            ts=start + timedelta(seconds=i * 15), app="Word", exe="winword.exe",
            window_title="Acme roadmap.docx - Word", document="Acme roadmap.docx"))
    engine.sync_outlook(DAY)
    engine.suggest(DAY)

    win = ReviewWindow(engine, DAY)
    try:
        win.table.selectRow(0)
        win.show_evidence()
        text = win.evidence.toPlainText()
        assert "What you did" in text
        assert "Why it is attributed here" in text
        assert "shares" in text
    finally:
        win.close()
