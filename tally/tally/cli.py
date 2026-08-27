"""Command line for Tally.

    tally setup              create config, sign in, check the connection
    tally track              record activity in the foreground (Ctrl+C to stop)
    tally scan [--date]      pull Outlook + build suggestions, print them
    tally approve [--date]   write suggested entries to the Outlook calendar
    tally review             open the desktop review window
    tally status             what is configured and what is recorded
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta

from . import __version__
from .config import (
    config_path,
    data_dir,
    load_config,
    write_default_config,
    write_default_rules,
)
from .engine import TallyEngine
from .models import EntryStatus


def parse_day(value: str | None) -> date:
    if not value or value == "today":
        return date.today()
    if value == "yesterday":
        return date.today() - timedelta(days=1)
    return datetime.strptime(value, "%Y-%m-%d").date()


def _engine(args) -> TallyEngine:
    return TallyEngine(load_config())


# ------------------------------------------------------------------- commands


def cmd_setup(args) -> int:
    config_file = write_default_config()
    rules_file = write_default_rules()
    print(f"Config: {config_file}")
    print(f"Rules:  {rules_file}")
    print(f"Data:   {data_dir()}")

    config = load_config()
    if config.backend == "graph" and not config.graph.client_id:
        print(
            "\nNo Azure client_id set yet. Either:\n"
            f"  1. Follow docs/SETUP.md, then put the client ID in {config_file}, or\n"
            f"  2. Set 'backend: outlook_com' in {config_file} to drive the Outlook\n"
            "     desktop app instead - no registration needed."
        )
        return 1

    print("\nConnecting to Outlook...")
    try:
        engine = TallyEngine(config)
        who = engine.backend.connect()
        print(f"Signed in as: {who}")
        engine.calendar_id()
        print(f"Timesheet calendar ready ({config.timesheet.calendar_name}).")
        return 0
    except Exception as exc:
        print(f"Could not connect: {exc}", file=sys.stderr)
        return 1


def cmd_track(args) -> int:
    from .activity.monitor import ActivityRecorder, ForegroundSampler

    config = load_config()
    engine = TallyEngine(config)
    sampler = ForegroundSampler(engine.classifier.app_names)
    if not sampler.available:
        print("Activity tracking only runs on Windows.", file=sys.stderr)
        return 1

    recorder = ActivityRecorder(
        engine.store, sampler, engine.redactor, config.tracking.poll_seconds
    )
    recorder.start()
    print(f"Recording every {config.tracking.poll_seconds}s. Ctrl+C to stop.")
    try:
        while True:
            recorder.wait(5)
            last = recorder.last_sample
            if last:
                detail = last.document or last.window_title
                print(f"\r{last.ts.astimezone():%H:%M:%S}  {last.app}: {detail[:50]:<50}",
                      end="", flush=True)
    except KeyboardInterrupt:
        recorder.stop()
        print("\nStopped.")
    return 0


def _print_entries(engine: TallyEngine, day: date) -> None:
    entries = engine.entries_for(day)
    if not entries:
        print("No entries.")
        return

    print(f"\n{'Time':<13} {'Hrs':>5}  {'Conf':>4}  {'Project':<24} {'Narrative'}")
    print("-" * 100)
    for entry in entries:
        span = f"{entry.start.astimezone():%H:%M}-{entry.end.astimezone():%H:%M}"
        flag = {"written": "*", "rejected": "x", "accepted": "+"}.get(entry.status.value, " ")
        print(
            f"{flag}{span:<12} {entry.hours:>5.2f}  {entry.confidence:>3.0%}  "
            f"{entry.project[:24]:<24} {entry.narrative[:44]}"
        )
    print("-" * 100)
    totals = engine.day_totals(day)
    grand = sum(totals.values())
    for project, hours in totals.items():
        print(f"{'':14}{hours:>5.2f}  {project}")
    print(f"{'':14}{grand:>5.2f}  TOTAL")
    print("\n* written to Outlook   + accepted   x rejected")


def cmd_scan(args) -> int:
    day = parse_day(args.date)
    engine = _engine(args)
    print(f"Scanning {day:%A %d %B %Y}...")
    try:
        mail, meetings = engine.sync_outlook(day)
        print(f"Outlook: {mail} sent messages, {meetings} meetings.")
    except Exception as exc:
        print(f"Outlook sync failed ({exc}). Using activity data only.", file=sys.stderr)

    blocks = engine.blocks_for(day)
    print(f"Activity: {len(blocks)} blocks recorded.")
    engine.suggest(day)
    _print_entries(engine, day)
    return 0


def cmd_approve(args) -> int:
    day = parse_day(args.date)
    engine = _engine(args)
    pending = [
        e for e in engine.entries_for(day)
        if e.status in (EntryStatus.PENDING, EntryStatus.ACCEPTED)
    ]
    if not pending:
        print("Nothing to write.")
        return 0

    _print_entries(engine, day)
    if not args.yes:
        answer = input(f"\nWrite {len(pending)} entries to Outlook? [y/N] ").strip().lower()
        if answer != "y":
            print("Cancelled.")
            return 1

    written, errors = engine.approve_all(pending)
    print(f"Wrote {written} entries to '{engine.config.timesheet.calendar_name}'.")
    for error in errors:
        print(f"  failed: {error}", file=sys.stderr)
    return 1 if errors else 0


def cmd_review(args) -> int:
    try:
        from .ui.app import run
    except ImportError as exc:
        print(f"The review window needs PySide6: pip install PySide6 ({exc})", file=sys.stderr)
        return 1
    return run(parse_day(args.date))


def cmd_status(args) -> int:
    config = load_config()
    engine = TallyEngine(config)
    day = date.today()
    blocks = engine.blocks_for(day)
    tracked = sum((b.duration for b in blocks), timedelta())
    print(f"Tally {__version__}")
    print(f"  config    {config_path()}")
    print(f"  database  {config.db_path}")
    print(f"  backend   {config.backend}")
    print(f"  calendar  {config.timesheet.calendar_name}")
    print(f"  rounding  {config.timesheet.rounding_minutes} min")
    print(f"  narrative {config.narrative.mode}")
    print(f"\nToday: {len(blocks)} activity blocks, {tracked.total_seconds() / 3600:.2f} h tracked.")
    entries = engine.entries_for(day)
    written = sum(1 for e in entries if e.status is EntryStatus.WRITTEN)
    print(f"       {len(entries)} entries ({written} written to Outlook).")
    return 0


def cmd_purge(args) -> int:
    engine = _engine(args)
    removed = engine.purge_old_samples(args.keep_days)
    print(f"Removed {removed} raw activity samples older than {args.keep_days} days.")
    return 0


# ---------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tally", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"tally {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("setup", help="create config files and check the Outlook connection"
                   ).set_defaults(func=cmd_setup)
    sub.add_parser("track", help="record activity in the foreground"
                   ).set_defaults(func=cmd_track)

    scan = sub.add_parser("scan", help="pull Outlook and build suggestions")
    scan.add_argument("--date", help="YYYY-MM-DD, 'today' or 'yesterday'")
    scan.set_defaults(func=cmd_scan)

    approve = sub.add_parser("approve", help="write suggestions to the Outlook calendar")
    approve.add_argument("--date", help="YYYY-MM-DD, 'today' or 'yesterday'")
    approve.add_argument("-y", "--yes", action="store_true", help="skip the confirmation")
    approve.set_defaults(func=cmd_approve)

    review = sub.add_parser("review", help="open the desktop review window")
    review.add_argument("--date", help="YYYY-MM-DD, 'today' or 'yesterday'")
    review.set_defaults(func=cmd_review)

    sub.add_parser("status", help="show configuration and today's totals"
                   ).set_defaults(func=cmd_status)

    purge = sub.add_parser("purge", help="delete old raw activity samples")
    purge.add_argument("--keep-days", type=int, default=30)
    purge.set_defaults(func=cmd_purge)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
