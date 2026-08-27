"""Local SQLite store.

Everything Tally learns about your day stays in this file on your own
machine. Nothing is uploaded anywhere except the finished time entries, which
go back into your own Outlook calendar.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .models import (
    ActivitySample,
    Evidence,
    EntryStatus,
    SourceItem,
    SourceKind,
    TimeEntry,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id            INTEGER PRIMARY KEY,
    ts            TEXT NOT NULL,
    app           TEXT NOT NULL,
    exe           TEXT NOT NULL,
    window_title  TEXT NOT NULL DEFAULT '',
    document      TEXT,
    url           TEXT,
    idle_seconds  REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts);

CREATE TABLE IF NOT EXISTS source_items (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    start         TEXT NOT NULL,
    end           TEXT NOT NULL,
    subject       TEXT NOT NULL DEFAULT '',
    participants  TEXT NOT NULL DEFAULT '[]',
    preview       TEXT NOT NULL DEFAULT '',
    categories    TEXT NOT NULL DEFAULT '[]',
    organizer     TEXT NOT NULL DEFAULT '',
    is_organizer  INTEGER NOT NULL DEFAULT 0,
    attachments   TEXT NOT NULL DEFAULT '[]',
    web_link      TEXT NOT NULL DEFAULT '',
    UNIQUE(kind, external_id)
);
CREATE INDEX IF NOT EXISTS idx_source_start ON source_items(start);

CREATE TABLE IF NOT EXISTS entries (
    id            INTEGER PRIMARY KEY,
    start         TEXT NOT NULL,
    end           TEXT NOT NULL,
    project       TEXT NOT NULL DEFAULT '',
    client        TEXT NOT NULL DEFAULT '',
    code          TEXT NOT NULL DEFAULT '',
    narrative     TEXT NOT NULL DEFAULT '',
    billable      INTEGER NOT NULL DEFAULT 1,
    confidence    REAL NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'pending',
    evidence      TEXT NOT NULL DEFAULT '[]',
    fingerprint   TEXT NOT NULL DEFAULT '',
    event_id      TEXT NOT NULL DEFAULT '',
    UNIQUE(fingerprint)
);
CREATE INDEX IF NOT EXISTS idx_entries_start ON entries(start);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _parse(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Store:
    """Thin repository over SQLite. Safe to use from one thread at a time."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), detect_types=0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------------------------------------------------------------- samples

    def add_sample(self, s: ActivitySample) -> None:
        self.conn.execute(
            "INSERT INTO samples (ts, app, exe, window_title, document, url, idle_seconds)"
            " VALUES (?,?,?,?,?,?,?)",
            (_iso(s.ts), s.app, s.exe, s.window_title, s.document, s.url, s.idle_seconds),
        )
        self.conn.commit()

    def samples_between(self, start: datetime, end: datetime) -> list[ActivitySample]:
        rows = self.conn.execute(
            "SELECT * FROM samples WHERE ts >= ? AND ts < ? ORDER BY ts",
            (_iso(start), _iso(end)),
        ).fetchall()
        return [
            ActivitySample(
                ts=_parse(r["ts"]),
                app=r["app"],
                exe=r["exe"],
                window_title=r["window_title"],
                document=r["document"],
                url=r["url"],
                idle_seconds=r["idle_seconds"],
            )
            for r in rows
        ]

    def purge_samples_before(self, cutoff: datetime) -> int:
        """Housekeeping: raw samples are only needed until entries are approved."""
        cur = self.conn.execute("DELETE FROM samples WHERE ts < ?", (_iso(cutoff),))
        self.conn.commit()
        return cur.rowcount

    # ----------------------------------------------------------- source items

    def upsert_source_items(self, items: Iterable[SourceItem]) -> int:
        n = 0
        for it in items:
            self.conn.execute(
                "INSERT INTO source_items (kind, external_id, start, end, subject,"
                " participants, preview, categories, organizer, is_organizer,"
                " attachments, web_link) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(kind, external_id) DO UPDATE SET"
                " start=excluded.start, end=excluded.end, subject=excluded.subject,"
                " participants=excluded.participants, preview=excluded.preview,"
                " categories=excluded.categories, organizer=excluded.organizer,"
                " is_organizer=excluded.is_organizer, attachments=excluded.attachments,"
                " web_link=excluded.web_link",
                (
                    it.kind.value,
                    it.external_id,
                    _iso(it.start),
                    _iso(it.end),
                    it.subject,
                    json.dumps(it.participants),
                    it.preview,
                    json.dumps(it.categories),
                    it.organizer,
                    int(it.is_organizer),
                    json.dumps(it.attachments),
                    it.web_link,
                ),
            )
            n += 1
        self.conn.commit()
        return n

    def source_items_between(self, start: datetime, end: datetime) -> list[SourceItem]:
        rows = self.conn.execute(
            "SELECT * FROM source_items WHERE end >= ? AND start < ? ORDER BY start",
            (_iso(start), _iso(end)),
        ).fetchall()
        return [
            SourceItem(
                kind=SourceKind(r["kind"]),
                external_id=r["external_id"],
                start=_parse(r["start"]),
                end=_parse(r["end"]),
                subject=r["subject"],
                participants=json.loads(r["participants"]),
                preview=r["preview"],
                categories=json.loads(r["categories"]),
                organizer=r["organizer"],
                is_organizer=bool(r["is_organizer"]),
                attachments=json.loads(r["attachments"]),
                web_link=r["web_link"],
            )
            for r in rows
        ]

    # ---------------------------------------------------------------- entries

    def save_entry(self, e: TimeEntry) -> int:
        """Insert or update by fingerprint.

        A user-edited entry is never silently overwritten by a later scan: the
        ON CONFLICT branch leaves project/narrative alone once the entry has
        moved out of 'pending'.
        """
        cur = self.conn.execute(
            "INSERT INTO entries (start, end, project, client, code, narrative,"
            " billable, confidence, status, evidence, fingerprint, event_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(fingerprint) DO UPDATE SET"
            "   start=excluded.start, end=excluded.end,"
            "   project=CASE WHEN entries.status='pending' THEN excluded.project ELSE entries.project END,"
            "   client=CASE WHEN entries.status='pending' THEN excluded.client ELSE entries.client END,"
            "   code=CASE WHEN entries.status='pending' THEN excluded.code ELSE entries.code END,"
            "   narrative=CASE WHEN entries.status='pending' THEN excluded.narrative ELSE entries.narrative END,"
            "   confidence=excluded.confidence, evidence=excluded.evidence",
            (
                _iso(e.start),
                _iso(e.end),
                e.project,
                e.client,
                e.code,
                e.narrative,
                int(e.billable),
                e.confidence,
                e.status.value,
                e.evidence_json(),
                e.fingerprint,
                e.event_id,
            ),
        )
        self.conn.commit()
        if cur.lastrowid:
            return cur.lastrowid
        row = self.conn.execute(
            "SELECT id FROM entries WHERE fingerprint = ?", (e.fingerprint,)
        ).fetchone()
        return row["id"] if row else 0

    def update_entry(self, e: TimeEntry) -> None:
        self.conn.execute(
            "UPDATE entries SET start=?, end=?, project=?, client=?, code=?,"
            " narrative=?, billable=?, status=?, event_id=? WHERE id=?",
            (
                _iso(e.start),
                _iso(e.end),
                e.project,
                e.client,
                e.code,
                e.narrative,
                int(e.billable),
                e.status.value,
                e.event_id,
                e.id,
            ),
        )
        self.conn.commit()

    def entries_between(
        self, start: datetime, end: datetime, status: EntryStatus | None = None
    ) -> list[TimeEntry]:
        sql = "SELECT * FROM entries WHERE start >= ? AND start < ?"
        args: list = [_iso(start), _iso(end)]
        if status:
            sql += " AND status = ?"
            args.append(status.value)
        sql += " ORDER BY start"
        return [self._row_to_entry(r) for r in self.conn.execute(sql, args).fetchall()]

    def known_fingerprints(self, start: datetime, end: datetime) -> set[str]:
        rows = self.conn.execute(
            "SELECT fingerprint FROM entries WHERE start >= ? AND start < ?",
            (_iso(start), _iso(end)),
        ).fetchall()
        return {r["fingerprint"] for r in rows}

    def _row_to_entry(self, r: sqlite3.Row) -> TimeEntry:
        return TimeEntry(
            id=r["id"],
            start=_parse(r["start"]),
            end=_parse(r["end"]),
            project=r["project"],
            client=r["client"],
            code=r["code"],
            narrative=r["narrative"],
            billable=bool(r["billable"]),
            confidence=r["confidence"],
            status=EntryStatus(r["status"]),
            evidence=[Evidence.from_dict(d) for d in json.loads(r["evidence"])],
            fingerprint=r["fingerprint"],
            event_id=r["event_id"],
        )

    # --------------------------------------------------------------------- kv

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO kv (key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()
