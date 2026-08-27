# Tally

A Windows timesheet assistant. It reconstructs your working day from your
Outlook 365 sent mail, your calendar and what you actually had on screen,
proposes time entries, and — once you have approved them — writes them back
to a dedicated calendar in Outlook.

The design rule is that **nothing reaches your calendar until you have looked
at it**. Tally proposes, you correct, then you approve.

![The review window](docs/review-window.png)

## What it does

| | |
|---|---|
| **Reads Sent Items** | Every message you sent, when, to whom, about what. (Not the Outbox — see the note below.) |
| **Reads your calendar** | Meetings you actually had, with recurring series expanded into real occurrences. |
| **Watches your screen time** | Which application and which document was in front of you, sampled every 15 seconds. No keystrokes, no screen contents. |
| **Works out what it was** | Rules you control map the evidence onto clients, projects and job codes. |
| **Explains itself** | Every entry lists the emails, meetings and documents it was built from. |
| **Writes it back** | Approved entries become events on a separate `Timesheet` calendar in Outlook, rounded to your billing increment. |

### A note on the Outbox

The Outbox is a transient folder — a message sits there for a second or two
before the transport picks it up, so at any given moment it is almost always
empty. The record of what you actually sent is **Sent Items**, and that is
what Tally scans.

## Quick start

```powershell
git clone <this repo>
cd tally
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

tally setup          # writes config, signs you in to Outlook
tally track          # start recording (leave this running, or use the window)
tally scan           # pull Outlook and build today's suggestions
tally review         # open the review window, edit, approve
```

Day to day you only need `tally review` — it records in the background,
scans on demand and approves from the same window.

## Connecting to Outlook

Two backends, chosen by `backend:` in `config.yaml`:

**`graph`** (recommended) — the Microsoft 365 cloud API. Works when Outlook is
closed, reads server-side, and is what you want for anything scheduled. Needs
a free Azure app registration: see [docs/SETUP.md](docs/SETUP.md), about five
minutes.

**`outlook_com`** — automates the Outlook desktop app already signed in on
your PC, the way a VBA macro would. No registration, no API permissions, no
IT approval. Use this if your organisation will not approve an app
registration. Outlook has to be running, and it is Windows-only.

If you are on a managed corporate device and unsure which you can get
approved, start with `outlook_com` — it needs permission from nobody.

## How a day gets reconstructed

Three streams of evidence land on one timeline and have to be reconciled
into non-overlapping entries. Tally trusts them in this order:

1. **Meetings** are authoritative — they have a real start and end, so they
   carve their span out of the timeline first. A meeting is never merged with
   anything, so it always appears as its own line.
2. **Activity** fills the time meetings do not claim. Samples are collapsed
   into blocks per application and document; idle time is dropped, brief
   detours are absorbed into the work either side of them.
3. **Sent mail** is a point in time. A message sent while you were already
   working becomes evidence about that block. A message sent during a gap
   creates a short inferred drafting entry ending at the send time.

Then each segment is classified by your rules, adjacent segments on the same
matter are merged, and everything is rounded up to your billing increment —
capped so that rounding can never invent an overlap.

### Work the rules don't recognise

You spend fifty minutes in `Board pack Aug 2026.docx` and no rule mentions
that file. Rather than shrug and write "Unassigned", Tally compares the
document name against the subjects of that day's mail and meetings. It finds
an email called *Board pack circulation*, which **is** attributable, and lets
the document inherit that context — the normal rules then classify it.

Two guards keep this honest. A shared word has to be distinctive (matching on
*report* or *final* would connect everything to everything), and the link is
recorded as its own line of evidence, shown separately in the review window
under **Why it is attributed here**. So the answer to "why is this billed to
the board?" is always a specific thing you can look at.

In the screenshot above this recovered about a third of the day that would
otherwise have been unattributed.

## Telling it about your work

`rules.yaml` is where you describe your matters. Rules run top to bottom,
first match wins, so specific rules go first:

```yaml
rules:
  - name: Acme Foundation
    domains: [acmefoundation.org]      # anyone from this domain
    project: Acme Foundation programme
    client: Acme Foundation
    code: ACME-2026

  - name: Finance and reporting
    any:                               # any one of these is enough
      - document: '(?i)(budget|forecast|management accounts)'
      - subject:  '(?i)\b(budget|audit|payroll)\b'
    project: Finance & Reporting
    code: FIN-01
    billable: false
```

Matchable fields: `domains`, `participants`, `subject`, `title`, `document`,
`url`, `categories`, `app`. Every field is optional; all the ones you supply
must match. A starter file with worked examples is created on first run.

Getting these right is most of the value. Start with five or six rules for
your biggest recurring commitments and add to them as you review each day.

## Descriptions

By default descriptions are built from the evidence with no network call —
deterministic, instant, and usually fine:

> Meeting: Acme Foundation progress call (with Jo Patel, Sam Reed)
> Correspondence re Q3 budget variance with Finance; Working on Q3 budget.xlsx (Excel)

Set `narrative.mode: llm` in `config.yaml` to have Claude write them instead.
Only the evidence summary is sent — subjects, attendee names, document titles.
Message bodies never leave the machine, and if the call fails the template
description is used instead.

## Privacy

This matters more than usual for a tool that watches what you do, so the
design is deliberate:

- **Everything stays local.** Activity lives in a SQLite file in
  `%APPDATA%\Tally`. The only thing that leaves your machine is the finished
  time entries, which go into your own Outlook calendar.
- **No keylogging, no screenshots.** Tally reads the foreground window's
  title, the owning executable and the seconds since your last input. That is
  all.
- **Redaction before storage.** Any window title matching
  `redact_title_patterns` is stored as the application name only, with the
  title replaced by `[private]`. The banking, medical and personal-messaging
  patterns are on by default — add your own. The time is still counted; the
  subject matter is not recorded.
- **Ignore lists.** Applications in `ignore_executables` are never recorded.
- **Raw samples expire.** `tally purge --keep-days 30` deletes the raw
  sample rows; approved entries are unaffected.

If someone else administers your machine, check your employer's policy before
running any activity tracker, including this one.

## Commands

```
tally setup                 create config files, sign in, check the connection
tally track                 record activity in the foreground (Ctrl+C to stop)
tally scan  [--date ...]    pull Outlook and rebuild suggestions
tally approve [--date ...]  write suggestions to the Outlook calendar
tally review [--date ...]   open the review window
tally status                what is configured and what has been recorded
tally purge --keep-days 30  delete old raw activity samples
```

`--date` accepts `today`, `yesterday` or `YYYY-MM-DD`.

## Running it every day

To start recording at login, see [docs/SETUP.md](docs/SETUP.md#running-at-login).
To build a single `.exe`, see [docs/SETUP.md](docs/SETUP.md#building-an-exe).

## Layout

```
tally/
  models.py            plain data types shared by every layer
  config.py            config + rules loading, %APPDATA% locations
  storage.py           SQLite store
  engine.py            orchestration: scan a day, suggest, approve
  cli.py               command line
  activity/
    monitor.py         foreground-window sampler (ctypes, no pywin32 needed)
    sessionizer.py     samples -> work blocks
    redact.py          privacy filter, applied before anything is stored
  backends/
    auth.py            MSAL sign-in with a cached token
    graph.py           Microsoft 365 cloud API
    outlook_com.py     Outlook desktop over COM
  suggest/
    classifier.py      rules -> client/project/code
    linker.py          attributing documents by name similarity
    matcher.py         the timeline reconciliation
    narrative.py       description text, template or LLM
  ui/app.py            the review window
tests/                 87 tests, no Windows or network needed
```

The matching, sessionising and linking logic is pure — no I/O — which is why
the awkward cases (idle time, rounding overlaps, meeting priority, duplicate
suppression) are all covered by tests that run anywhere:

```bash
pip install pytest PySide6
QT_QPA_PLATFORM=offscreen python -m pytest tests -q
```

## Limits worth knowing

- Activity tracking is Windows-only. Everything else, including the review
  window and the Graph backend, runs anywhere.
- Document names come from window titles, which is reliable for Office and
  PDF apps and useless for browsers — a browser tab is a page, not a
  document, so browser time is attributed by application only.
- Time in a meeting is taken from the calendar, not from whether you actually
  turned up. Decline or delete what you did not attend.
- The suggestions are a first draft. Review them.
