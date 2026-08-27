# Timesheet Widget

A small desktop widget for logging work and pushing it into Outlook.

* **Time a task** - pick a task from the dropdown, hit **Start**, hit **Stop** when you're done.
* **Or type it in** - **+ Add entry manually** for work you did away from the keyboard.
* **Send it to Outlook** - every entry has a **Send to Outlook** button that opens a dialog
  where you choose exactly which calendar the appointment goes to, and tweak the subject,
  times, categories, reminder and free/busy status before it is created.

![The widget](docs/widget.png)

Nothing is sent anywhere automatically: exporting is always a deliberate click after the
entry has been logged or the timer stopped.

## Running it

You need Python 3.9 or newer. Tkinter ships with the python.org installers on Windows and
macOS; on Debian/Ubuntu run `sudo apt install python3-tk`.

```
# Windows
run.bat

# macOS / Linux
./run.sh

# or, from anywhere
python -m timesheet_widget
```

Your tasks, entries and settings live in a single JSON file:

| Platform | Location |
| --- | --- |
| Windows | `%APPDATA%\TimesheetWidget\timesheet.json` |
| macOS | `~/Library/Application Support/TimesheetWidget/timesheet.json` |
| Linux | `~/.local/share/TimesheetWidget/timesheet.json` |

Set `TIMESHEET_WIDGET_HOME` to keep the data somewhere else (a synced folder, for example).

## Getting work into Outlook

The widget has three ways to reach Outlook. **Settings → Outlook connection** picks one, or
leave it on *Choose automatically* and it uses the best one available on your machine.

### 1. Outlook desktop (Windows) - recommended if you have Outlook installed

Talks to the running Outlook client directly, so the calendar dropdown lists **every**
calendar in every mailbox you have open, including shared and secondary calendars. The
appointment is written straight into the one you pick - no files, no sign-in.

```
pip install pywin32
```

### 2. Microsoft 365 / Outlook on the web - works on any platform

Signs in through your browser with your Microsoft account and lists the calendars on it.

The first export opens the normal Microsoft sign-in page in your default browser. Sign in
there, approve the calendar permission once, and the widget picks up from the redirect and
carries on - nothing to type back in. After that it stays signed in.

**One-off app registration:**

1. Go to <https://entra.microsoft.com> → **App registrations** → **New registration**.
2. Name it anything (e.g. *Timesheet Widget*) and choose **Accounts in any organizational
   directory and personal Microsoft accounts**.
3. Under **Redirect URI**, pick the **Public client/native (mobile & desktop)** platform and
   enter `http://localhost`. (Or add it afterwards under **Authentication** → **Add a
   platform** → **Mobile and desktop applications**.)
4. Copy the **Application (client) ID** into **Settings → Application (client) id** in the
   widget. Leave *Tenant* as `common` unless your IT team tells you otherwise.

Some workplaces require an administrator to approve new app registrations - if that is
blocked for you, use option 1 or 3 instead.

**How the sign-in works.** OAuth 2.0 authorization code flow with PKCE, which is what
Microsoft recommends for desktop apps: no client secret, no embedded browser, and no
password ever passes through the widget. The redirect comes back to a short-lived server on
`127.0.0.1` on a random port, which checks the `state` value, takes the single authorization
code and shuts down. Only the refresh token is kept, in your data directory, readable by
your user account alone; **Settings → Sign out of Microsoft 365** deletes it. The widget asks
for one permission, `Calendars.ReadWrite`.

### 3. Calendar file (.ics) - always available, no setup

Writes a standard `.ics` file and hands it to Outlook, which opens it as an appointment.
Choose the calendar there: **Save & Close** puts it in your default calendar, or use
**File → Move → Other Folder** first to file it elsewhere. This is the fallback when Outlook
desktop and Microsoft 365 are not set up, and it works with Apple Calendar and Google
Calendar too.

![Choosing the calendar](docs/export-dialog.png)

## Day-to-day use

**The BOQ task list.** A fresh install is pre-loaded with the 92 claim items from the
Bill of Quantities, each named `Claim Item: Description` (for example
`G15.01: Overnight accommodation`), so timing work is pick-and-start. The picker shows them all in one scrollable list, and
each item's claim phase rides along as its Outlook category on exported events. If you already have a
data file, **Tasks → Add BOQ items** merges any missing claim items without disturbing
your own tasks or duplicating anything. When the BOQ changes, regenerate the list with
`python packaging/import_boq.py path/to/BOQ.xlsx`.

**Timing work.** Choose a task (or type a new name - it is remembered), add an optional note
for the calendar subject, and press **Start**. The elapsed time keeps counting if you close
the widget, and is picked back up when you reopen it. **Stop** logs the entry; **Discard**
throws it away.

**Manual entries.** Give a date and a start and end time, or a start time and a duration
(`90`, `1:30`, `1h30` and `45m` all work). Times accept `9`, `09:05`, `0905` and `2:15pm`.
An end time earlier than the start is treated as work that ran past midnight.

**Rounding.** Entries snap to the step set in Settings (15 minutes by default): the start
moves to the nearest step and the duration is rounded up to a whole number of steps, so 32
minutes of work is logged as 45. Set it to *Exact minutes* to keep the real times.

**Editing.** Double-click any entry to change it. You can also adjust the subject and times
in the export dialog itself - the changes are saved back onto the entry.

**Mini mode.** The collapse button in the header (or `Ctrl+M`) shrinks the widget to a
taskbar-height strip showing the task, the running clock and a Start/Stop button:

![The mini bar](docs/compact-bar.png)

The bar has no title bar - drag anywhere on it to move it, and it remembers where you left
it. The pin keeps it above other windows (on by default; click to release). The brackets
bring the full window back, as does stopping the timer when the export prompt is on, or
pressing Start with no task chosen - both need the full window. The widget reopens in
whichever mode you closed it in.

**Which calendar.** The dialog remembers the last calendar you used for that task and
preselects it, so repeat work is two clicks. Sent entries are greyed out in the list and
marked *Sent*.

**CSV.** **••• → Export timesheet as CSV…** opens a range picker - this week, last week,
this month, last month, today, everything, or any custom From/To dates - shows how many
entries and hours the range covers, and saves them (date, start, end, hours, task, notes,
calendar) for pasting into a timesheet or claim. The suggested filename carries the range,
e.g. `timesheet-2026-08-01-to-2026-08-31.csv`.

Shortcuts: `Ctrl+N` adds a manual entry, `Ctrl+Enter` starts or stops the timer, `Ctrl+M` toggles mini mode.

## How it looks

A light-grey canvas with white rounded cards, one accent colour, hairline separators and
system-style controls (pill buttons, toggles, pop-up menus), drawn to follow Apple's design
conventions. **Settings → Appearance** switches between light, dark, or following the
system. On Windows the type falls back from SF Pro to Segoe UI Variable automatically.

## Making it feel like an app

**Windows** - right-click `run.bat` → **Send to** → **Desktop (create shortcut)**. To start
it with Windows, press `Win+R`, run `shell:startup`, and drop the shortcut in there. `run.bat`
uses `pythonw` when it is available, so no console window appears.

**macOS** - **System Settings → General → Login Items** → add `run.sh`.

## Building an installer

The `packaging/` folder turns the widget into a normal installable app - Python is bundled
inside, so the person installing it needs nothing pre-installed.

**Windows** - produces `dist\TimesheetWidget-Setup-<version>.exe`:

1. Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) (free, one click).
2. Run `packaging\build-windows.bat`.

The Setup.exe installs per-user (no admin prompt), creates a Start-menu entry, and offers a
desktop shortcut and a "start when I sign in" option. Uninstall works from Windows Settings
like any other app, and never touches your logged entries. Without Inno Setup the script
still leaves a runnable `dist\Timesheet Widget\Timesheet Widget.exe`.

**macOS** - produces `dist/TimesheetWidget-<version>.dmg`:

```
packaging/build-macos.sh
```

Open the DMG and drag the app to Applications. The app is unsigned, so the first launch is
right-click → Open.

The pieces, if you want to adapt them: `packaging/timesheet_widget.spec` (the PyInstaller
build), `packaging/windows/installer.iss` (the Inno Setup script),
`packaging/make_icon.py` (draws `assets/icon.*`). Builds are not cross-platform - make the
Windows installer on Windows and the DMG on a Mac.

## Tests

```
python -m unittest discover -s tests -t .
```

67 tests cover time parsing and rounding, storage, the `.ics` output, the OAuth sign-in
(PKCE, the loopback redirect and the token exchange, driven end to end against a stand-in
Microsoft), the Outlook COM backend against a stand-in Outlook, and the widget itself
(timer, manual entry, export). The UI tests skip themselves automatically when there is no
display.

## How it fits together

```
timesheet_widget/
  app.py            entry point
  models.py         Task and TimeEntry
  storage.py        JSON store: tasks, entries, settings, running timer
  util.py           time parsing, rounding, formatting, data locations
  exporters/
    base.py         Calendar / ExportOptions / Exporter interface
    outlook_com.py  Outlook desktop over COM (Windows)
    graph.py        Microsoft Graph, OAuth sign-in (auth code + PKCE)
    ics_file.py     .ics writer
  ui/
    main_window.py  the widget
    compact_bar.py  the taskbar-height mini mode
    dialogs.py      manual entry, tasks, settings
    export_dialog.py  review the event, pick the calendar
    theme.py        colours and ttk styling
    async_task.py   keeps calendar calls off the UI thread
```

Adding another calendar service means writing one class with `list_calendars()` and
`export()` and registering it in `exporters/__init__.py`; the UI picks it up from there.
