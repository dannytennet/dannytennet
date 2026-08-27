# Setting up Tally

## 1. Install

Python 3.10 or newer. On Windows the easiest route is the official installer
from python.org (tick "Add Python to PATH").

```powershell
cd tally
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Then create the config files:

```powershell
tally setup
```

This writes `config.yaml` and `rules.yaml` into `%APPDATA%\Tally` and tells
you where they are.

## 2. Connect to Outlook

Pick one of the two backends.

### Option A — Outlook desktop (no approvals needed)

Set this in `config.yaml`:

```yaml
backend: outlook_com
```

and install the COM bridge:

```powershell
pip install pywin32
```

That's it. Tally drives the Outlook desktop app that is already signed in on
your PC, the same way a VBA macro would. Nothing to register, no API
permissions, no administrator involved.

The trade-offs: Outlook must be running when Tally scans, it is Windows-only,
and it is slower than Graph on a large mailbox.

**Start here if you are on a managed work laptop.** You can move to Graph
later without losing any data.

### Option B — Microsoft Graph (recommended where you can)

Graph reads your mailbox server-side, works when Outlook is closed, and is
what you want if you ever schedule Tally to run unattended. It needs a free
app registration in your Microsoft 365 tenant.

1. Go to [portal.azure.com](https://portal.azure.com) and open
   **Microsoft Entra ID → App registrations → New registration**.
2. Name it `Tally`. Under **Supported account types** choose
   *Accounts in any organizational directory and personal Microsoft accounts*
   (this is what `tenant_id: common` in the config expects). If your
   organisation only allows single-tenant apps, choose the single-tenant
   option and put your **Directory (tenant) ID** in `tenant_id` instead.
3. Leave **Redirect URI** empty and click **Register**.
4. Open **Authentication**, scroll to **Advanced settings**, and set
   **Allow public client flows** to **Yes**. Device-code sign-in does not
   work without this.
5. Open **API permissions → Add a permission → Microsoft Graph →
   Delegated permissions** and add:

   | Permission | Why |
   |---|---|
   | `User.Read` | identify the signed-in mailbox |
   | `Mail.Read` | read Sent Items |
   | `Calendars.ReadWrite` | read meetings, create the timesheet calendar and its entries |

   These are all *delegated* permissions: Tally can only ever see what you
   can see. Click **Grant admin consent** if the button is available to you.
6. Copy the **Application (client) ID** from the Overview page into
   `config.yaml`:

   ```yaml
   backend: graph
   graph:
     client_id: "paste-the-id-here"
     tenant_id: common
   ```

7. Sign in:

   ```powershell
   tally setup
   ```

   A code appears; paste it at
   [microsoft.com/devicelogin](https://microsoft.com/devicelogin). The token
   is cached in `%APPDATA%\Tally\msal_cache.bin` and refreshes silently, so
   you do this once.

**If step 5 shows "Admin consent required" and you are not an admin**, your
tenant blocks user consent. Either ask IT to approve those three delegated
permissions, or use the `outlook_com` backend, which needs nothing from them.

## 3. Describe your work

Open `%APPDATA%\Tally\rules.yaml`. It ships with worked examples; replace
them with your own matters. Start with five or six rules covering your
biggest recurring commitments:

```yaml
rules:
  - name: Acme Foundation
    domains: [acmefoundation.org]
    project: Acme Foundation programme
    client: Acme Foundation
    code: ACME-2026
```

Then run a day and see what lands in "Unassigned" — each of those is a rule
you have not written yet. A week of this and most days classify themselves.

## 4. Check your privacy settings

Before you leave it running, look at `tracking.redact_title_patterns` in
`config.yaml` and add anything you do not want recorded — internet banking,
health portals, personal messaging. Titles matching those patterns are stored
as `[private]` with the application name only, so the time still counts but
the subject matter is not kept.

Add anything you want ignored completely to `ignore_executables`.

## Running at login

Recording only happens while Tally is running. To start it with Windows,
create a shortcut in the startup folder:

1. Press <kbd>Win</kbd>+<kbd>R</kbd>, type `shell:startup`, press Enter.
2. Create a shortcut in that folder pointing at:

   ```
   C:\path\to\tally\.venv\Scripts\pythonw.exe -m tally.cli review
   ```

   `pythonw.exe` (not `python.exe`) runs it without a console window.

The review window records in the background while it is open, so this both
starts tracking and gives you somewhere to approve the day from.

If you would rather record headlessly and only open the window when you need
it, point the shortcut at `-m tally.cli track` instead.

### Reminding yourself to review

Task Scheduler, a daily trigger at 17:30, action:

```
C:\path\to\tally\.venv\Scripts\pythonw.exe -m tally.cli review --date today
```

## Building an .exe

```powershell
pip install pyinstaller
pyinstaller --noconsole --onefile --name Tally ^
  --collect-all PySide6 ^
  --add-data "tally/templates;tally/templates" ^
  run_tally.py
```

The result is `dist\Tally.exe`. It still reads and writes `%APPDATA%\Tally`,
so config, rules and history survive a rebuild.

## Where things live

| | |
|---|---|
| `%APPDATA%\Tally\config.yaml` | settings |
| `%APPDATA%\Tally\rules.yaml` | your client/project rules |
| `%APPDATA%\Tally\tally.db` | activity, Outlook cache, entries |
| `%APPDATA%\Tally\msal_cache.bin` | your sign-in token (Graph only) |

Set the `TALLY_HOME` environment variable to put them somewhere else.

To start completely fresh, close Tally and delete `tally.db`.

## Troubleshooting

**"No Azure client_id configured"** — you are on the `graph` backend without
finishing step 2. Either complete it or switch to `outlook_com`.

**Device sign-in fails immediately** — *Allow public client flows* is still
set to No (step 4).

**"Could not attach to Outlook"** — the `outlook_com` backend needs the
Outlook desktop app installed *and running*. The web version will not do.

**Nothing in the activity column** — recording only happens while Tally is
running. Check `tally status`, and note that tracking is Windows-only.

**Everything says "Unassigned"** — that is `rules.yaml` not describing your
work yet. Open a day in the review window, look at the evidence panel for a
few entries, and write rules matching what you see there.

**Entries appear twice in Outlook** — Tally recognises its own entries by a
fingerprint stored both locally and on the event. If you delete `tally.db`
after approving a day, re-approving it will create fresh events; delete the
old ones from the `Timesheet` calendar first.
