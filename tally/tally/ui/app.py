"""The review window.

The whole design rests on one idea: nothing reaches your Outlook calendar
until you have looked at it. Tally proposes, you correct, then you approve.
So the window is built around a single editable table for one day, with the
evidence for each row visible underneath it - if a suggestion looks wrong you
can see immediately what led to it.

Long operations (Outlook sync) run on a worker thread so the window never
freezes on a slow mailbox.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..config import load_config
from ..engine import TallyEngine
from ..models import EntryStatus, TimeEntry

COL_TIME, COL_HOURS, COL_PROJECT, COL_CODE, COL_NARRATIVE, COL_BILL, COL_CONF = range(7)
HEADERS = ["Time", "Hours", "Project", "Code", "Description", "Bill", "Confidence"]

# Entries below this are highlighted: they are the ones worth a second look.
LOW_CONFIDENCE = 0.5


class SyncWorker(QObject):
    """Runs the Outlook pull and rebuild off the UI thread."""

    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, engine: TallyEngine, day: date, fetch: bool):
        super().__init__()
        self.engine = engine
        self.day = day
        self.fetch = fetch

    def run(self) -> None:
        try:
            summary = ""
            if self.fetch:
                mail, meetings = self.engine.sync_outlook(self.day)
                summary = f"{mail} sent messages, {meetings} meetings"
            blocks = self.engine.blocks_for(self.day)
            self.engine.suggest(self.day)
            extra = f"{len(blocks)} activity blocks"
            self.finished.emit(f"{summary}, {extra}" if summary else extra)
        except Exception as exc:
            self.failed.emit(str(exc))


class ReviewWindow(QMainWindow):
    def __init__(self, engine: TallyEngine, day: date):
        super().__init__()
        self.engine = engine
        self.day = day
        self.entries: list[TimeEntry] = []
        self._loading = False
        self._thread: QThread | None = None
        self._recorder = None

        self.setWindowTitle("Tally - timesheet review")
        self.resize(1180, 720)
        self._build_ui()
        self._build_menu()
        self.refresh(fetch=False)
        self._start_recorder()

    # -------------------------------------------------------------- interface

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # --- day navigation -------------------------------------------------
        bar = QHBoxLayout()
        self.prev_button = QPushButton("<")
        self.prev_button.setFixedWidth(36)
        self.prev_button.clicked.connect(lambda: self.change_day(-1))
        self.next_button = QPushButton(">")
        self.next_button.setFixedWidth(36)
        self.next_button.clicked.connect(lambda: self.change_day(1))

        self.day_label = QLabel()
        font = QFont()
        font.setPointSize(13)
        font.setBold(True)
        self.day_label.setFont(font)

        self.scan_button = QPushButton("Scan Outlook")
        self.scan_button.setToolTip("Pull today's sent mail and meetings, then rebuild suggestions")
        self.scan_button.clicked.connect(lambda: self.refresh(fetch=True))

        self.rebuild_button = QPushButton("Rebuild")
        self.rebuild_button.setToolTip("Rebuild suggestions from data already downloaded")
        self.rebuild_button.clicked.connect(lambda: self.refresh(fetch=False, rebuild=True))

        bar.addWidget(self.prev_button)
        bar.addWidget(self.next_button)
        bar.addWidget(self.day_label, 1)
        bar.addWidget(self.rebuild_button)
        bar.addWidget(self.scan_button)
        layout.addLayout(bar)

        # --- entries table --------------------------------------------------
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NARRATIVE, QHeaderView.Stretch)
        for column in (COL_TIME, COL_HOURS, COL_CODE, COL_BILL, COL_CONF):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_PROJECT, QHeaderView.Interactive)
        self.table.setColumnWidth(COL_PROJECT, 200)
        self.table.itemChanged.connect(self.on_item_changed)
        self.table.itemSelectionChanged.connect(self.show_evidence)

        # --- evidence panel -------------------------------------------------
        self.evidence = QTextEdit()
        self.evidence.setReadOnly(True)
        self.evidence.setPlaceholderText(
            "Select an entry to see the emails, meetings and documents behind it."
        )

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.evidence)
        splitter.setSizes([460, 180])
        layout.addWidget(splitter, 1)

        # --- totals and actions ---------------------------------------------
        self.totals_label = QLabel()
        self.totals_label.setTextFormat(Qt.RichText)

        actions = QHBoxLayout()
        actions.addWidget(self.totals_label, 1)

        self.reject_button = QPushButton("Discard")
        self.reject_button.clicked.connect(self.reject_selected)
        self.approve_button = QPushButton("Approve selected")
        self.approve_button.clicked.connect(self.approve_selected)
        self.approve_all_button = QPushButton("Approve all")
        self.approve_all_button.setDefault(True)
        self.approve_all_button.clicked.connect(self.approve_all)

        actions.addWidget(self.reject_button)
        actions.addWidget(self.approve_button)
        actions.addWidget(self.approve_all_button)
        layout.addLayout(actions)

        self.setCentralWidget(root)
        self.setStatusBar(QStatusBar())

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        for label, slot, shortcut in (
            ("&Scan Outlook", lambda: self.refresh(fetch=True), "Ctrl+R"),
            ("&Approve all", self.approve_all, "Ctrl+Return"),
        ):
            action = QAction(label, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            file_menu.addAction(action)
        file_menu.addSeparator()
        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        tracking = self.menuBar().addMenu("&Tracking")
        self.tracking_action = QAction("Record activity", self, checkable=True)
        self.tracking_action.toggled.connect(self.toggle_recorder)
        tracking.addAction(self.tracking_action)

    # -------------------------------------------------------------- recording

    def _start_recorder(self) -> None:
        """Start background activity capture, if this platform supports it."""
        from ..activity.monitor import ActivityRecorder, ForegroundSampler

        sampler = ForegroundSampler(self.engine.classifier.app_names)
        if not sampler.available:
            self.tracking_action.setEnabled(False)
            self.tracking_action.setText("Record activity (Windows only)")
            return
        self._recorder = ActivityRecorder(
            self.engine.store, sampler, self.engine.redactor,
            self.engine.config.tracking.poll_seconds,
        )
        self._recorder.start()
        self.tracking_action.setChecked(True)

    def toggle_recorder(self, on: bool) -> None:
        if not self._recorder:
            return
        if on:
            self._recorder.start()
            self.statusBar().showMessage("Recording activity.", 3000)
        else:
            self._recorder.stop()
            self.statusBar().showMessage("Recording paused.", 3000)

    # ----------------------------------------------------------------- events

    def change_day(self, delta: int) -> None:
        self.day = self.day + timedelta(days=delta)
        self.refresh(fetch=False)

    def refresh(self, *, fetch: bool, rebuild: bool = False) -> None:
        self.day_label.setText(f"{self.day:%A %d %B %Y}")
        if not (fetch or rebuild):
            self.load_entries()
            return

        self._set_busy(True)
        self.statusBar().showMessage("Scanning..." if fetch else "Rebuilding...")
        self._thread = QThread(self)
        self._worker = SyncWorker(self.engine, self.day, fetch)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_sync_done)
        self._worker.failed.connect(self._on_sync_failed)
        self._thread.start()

    def _set_busy(self, busy: bool) -> None:
        for widget in (self.scan_button, self.rebuild_button, self.approve_all_button,
                       self.approve_button, self.reject_button):
            widget.setEnabled(not busy)

    def _finish_thread(self) -> None:
        if self._thread:
            self._thread.quit()
            self._thread.wait()
            self._thread = None
        self._set_busy(False)

    def _on_sync_done(self, summary: str) -> None:
        self._finish_thread()
        self.statusBar().showMessage(f"Found {summary}.", 6000)
        self.load_entries()

    def _on_sync_failed(self, message: str) -> None:
        self._finish_thread()
        self.statusBar().showMessage("Scan failed.", 6000)
        QMessageBox.warning(
            self, "Could not reach Outlook",
            f"{message}\n\nSuggestions from recorded activity are still available.",
        )
        self.load_entries()

    # ------------------------------------------------------------------ table

    def load_entries(self) -> None:
        self.entries = [
            e for e in self.engine.entries_for(self.day)
            if e.status is not EntryStatus.REJECTED
        ]
        self._loading = True
        self.table.setRowCount(len(self.entries))
        for row, entry in enumerate(self.entries):
            self._fill_row(row, entry)
        self._loading = False
        self.update_totals()
        self.evidence.clear()

    def _fill_row(self, row: int, entry: TimeEntry) -> None:
        written = entry.status is EntryStatus.WRITTEN
        span = f"{entry.start.astimezone():%H:%M} - {entry.end.astimezone():%H:%M}"

        cells = {
            COL_TIME: (span, False),
            COL_HOURS: (f"{entry.hours:.2f}", False),
            COL_PROJECT: (entry.project, not written),
            COL_CODE: (entry.code, not written),
            COL_NARRATIVE: (entry.narrative, not written),
            COL_CONF: (f"{entry.confidence:.0%}", False),
        }
        for column, (text, editable) in cells.items():
            item = QTableWidgetItem(text)
            if not editable:
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            if entry.confidence < LOW_CONFIDENCE and column == COL_CONF:
                # Amber, not red: low confidence is a prompt to check, not an error.
                item.setForeground(QColor("#b06000"))
            if written:
                item.setForeground(QColor("#6b7280"))
                item.setToolTip("Already written to your Outlook calendar")
            self.table.setItem(row, column, item)

        billable = QTableWidgetItem()
        billable.setFlags(
            (billable.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable
        )
        billable.setCheckState(Qt.Checked if entry.billable else Qt.Unchecked)
        self.table.setItem(row, COL_BILL, billable)

    def on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading or item.row() >= len(self.entries):
            return
        entry = self.entries[item.row()]
        column = item.column()
        if column == COL_PROJECT:
            entry.project = item.text()
        elif column == COL_CODE:
            entry.code = item.text()
        elif column == COL_NARRATIVE:
            entry.narrative = item.text()
        elif column == COL_BILL:
            entry.billable = item.checkState() == Qt.Checked
        else:
            return
        # An edit is a decision: mark it so a later rebuild leaves it alone.
        if entry.status is EntryStatus.PENDING:
            entry.status = EntryStatus.ACCEPTED
        self.engine.store.update_entry(entry)
        self.update_totals()

    def show_evidence(self) -> None:
        rows = {i.row() for i in self.table.selectedIndexes()}
        if len(rows) != 1:
            return
        entry = self.entries[rows.pop()]
        lines = [
            f"<b>{entry.project}</b>"
            + (f" &middot; {entry.client}" if entry.client else "")
            + (f" &middot; {entry.code}" if entry.code else ""),
            f"{entry.hours:.2f} hours &middot; confidence {entry.confidence:.0%} "
            f"&middot; {'billable' if entry.billable else 'non-billable'}",
            "<br><b>What you did</b><ul>",
        ]
        direct = [e for e in entry.evidence if not e.inferred]
        inferred = [e for e in entry.evidence if e.inferred]

        for item in direct:
            when = f"{item.start.astimezone():%H:%M}"
            detail = f" &ndash; {item.detail}" if item.detail else ""
            lines.append(f"<li>[{when}] <i>{item.kind.value}</i>: {item.label}{detail}</li>")
        lines.append("</ul>")

        if inferred:
            # Kept visually separate: this is reasoning, not a record of work.
            lines.append(
                "<b>Why it is attributed here</b><ul>"
                + "".join(
                    f"<li>{item.label} &ndash; <i>{item.detail}</i></li>"
                    for item in inferred
                )
                + "</ul>"
            )
        if entry.status is EntryStatus.WRITTEN:
            lines.append("<i>This entry is already on your Outlook calendar.</i>")
        self.evidence.setHtml("\n".join(lines))

    def update_totals(self) -> None:
        totals = self.engine.day_totals(self.day)
        grand = sum(totals.values())
        billable = sum(
            e.hours for e in self.entries
            if e.billable and e.status is not EntryStatus.REJECTED
        )
        parts = [f"<b>{grand:.2f} h</b> total", f"{billable:.2f} h billable"]
        top = list(totals.items())[:3]
        if top:
            parts.append(
                " &middot; ".join(f"{project} {hours:.2f}" for project, hours in top)
            )
        self.totals_label.setText(" &nbsp;|&nbsp; ".join(parts))

    # --------------------------------------------------------------- approval

    def _selected_entries(self) -> list[TimeEntry]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.entries[r] for r in rows if r < len(self.entries)]

    def approve_selected(self) -> None:
        self._write(self._selected_entries())

    def approve_all(self) -> None:
        self._write([e for e in self.entries if e.status is not EntryStatus.WRITTEN])

    def _write(self, entries: list[TimeEntry]) -> None:
        pending = [e for e in entries if e.status is not EntryStatus.WRITTEN]
        if not pending:
            self.statusBar().showMessage("Nothing new to write.", 4000)
            return

        calendar = self.engine.config.timesheet.calendar_name
        confirm = QMessageBox.question(
            self, "Write to Outlook",
            f"Write {len(pending)} entries ({sum(e.hours for e in pending):.2f} h) "
            f"to your '{calendar}' calendar?",
        )
        if confirm != QMessageBox.Yes:
            return

        self._set_busy(True)
        try:
            written, errors = self.engine.approve_all(pending)
        except Exception as exc:
            self._set_busy(False)
            QMessageBox.critical(self, "Could not write to Outlook", str(exc))
            return
        self._set_busy(False)

        if errors:
            QMessageBox.warning(
                self, "Some entries were not written",
                f"Wrote {written}. Failed:\n\n" + "\n".join(errors[:10]),
            )
        else:
            self.statusBar().showMessage(
                f"Wrote {written} entries to '{calendar}'.", 8000
            )
        self.load_entries()

    def reject_selected(self) -> None:
        selected = [e for e in self._selected_entries() if e.status is not EntryStatus.WRITTEN]
        if not selected:
            return
        for entry in selected:
            self.engine.reject(entry)
        self.statusBar().showMessage(f"Discarded {len(selected)} entries.", 4000)
        self.load_entries()

    # ----------------------------------------------------------------- teardown

    def closeEvent(self, event) -> None:
        if self._recorder:
            self._recorder.stop()
        self._finish_thread()
        super().closeEvent(event)


def build_window(day: date | None = None, engine: TallyEngine | None = None) -> ReviewWindow:
    """Construct the window. Split out so tests can build it without exec()."""
    engine = engine or TallyEngine(load_config())
    return ReviewWindow(engine, day or date.today())


def run(day: date | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Tally")
    window = build_window(day)
    window.show()
    return app.exec()
