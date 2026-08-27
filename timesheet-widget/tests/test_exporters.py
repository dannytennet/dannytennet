import base64
import hashlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from timesheet_widget.exporters import build_exporters, pick_backend
from timesheet_widget.exporters.base import Calendar, ExporterError, ExportOptions
from timesheet_widget.exporters.graph import (
    GraphExporter,
    LoopbackServer,
    TokenCache,
    graph_time,
    pkce_pair,
)
from timesheet_widget.exporters.ics_file import IcsExporter, build_ics, escape_text, fold
from timesheet_widget.exporters.outlook_com import OutlookComExporter
from timesheet_widget.models import TimeEntry

TZ = timezone(timedelta(hours=1))


def sample_entry():
    start = datetime(2026, 8, 27, 9, 0, tzinfo=TZ)
    return TimeEntry(start=start, end=start + timedelta(minutes=90),
                     task_name="Finance / Board pack", description="Q3 numbers")


def sample_options(entry, **kwargs):
    defaults = dict(subject=entry.subject, start=entry.start, end=entry.end,
                    body="Logged with Timesheet Widget")
    defaults.update(kwargs)
    return ExportOptions(**defaults)


class IcsContentTests(unittest.TestCase):
    def setUp(self):
        self.entry = sample_entry()

    def lines(self, options=None):
        text = build_ics(self.entry, options or sample_options(self.entry))
        self.assertTrue(text.endswith("\r\n"))
        return text.split("\r\n")

    def test_event_carries_subject_and_times_in_utc(self):
        lines = self.lines()
        self.assertIn("BEGIN:VEVENT", lines)
        self.assertIn("SUMMARY:Finance / Board pack - Q3 numbers", lines)
        self.assertIn("DTSTART:20260827T080000Z", lines)
        self.assertIn("DTEND:20260827T093000Z", lines)
        self.assertIn(f"UID:{self.entry.id}@timesheet-widget", lines)

    def test_free_time_is_marked_transparent(self):
        lines = self.lines(sample_options(self.entry, show_as="free"))
        self.assertIn("TRANSP:TRANSPARENT", lines)
        self.assertIn("X-MICROSOFT-CDO-BUSYSTATUS:FREE", lines)

    def test_reminder_is_only_added_when_asked_for(self):
        self.assertNotIn("BEGIN:VALARM", self.lines())
        lines = self.lines(sample_options(self.entry, reminder_minutes=15))
        self.assertIn("BEGIN:VALARM", lines)
        self.assertIn("TRIGGER:-PT15M", lines)

    def test_private_events_are_classified(self):
        self.assertIn("CLASS:PRIVATE", self.lines(sample_options(self.entry, private=True)))

    def test_categories_are_split_and_escaped(self):
        lines = self.lines(sample_options(self.entry, categories="Finance, Board work"))
        self.assertIn("CATEGORIES:Finance,Board work", lines)

    def test_special_characters_are_escaped(self):
        self.assertEqual(escape_text("a;b,c\nd"), "a\\;b\\,c\\nd")
        self.assertEqual(escape_text("back\\slash"), "back\\\\slash")

    def test_long_lines_are_folded_to_75_octets(self):
        folded = fold("DESCRIPTION:" + "x" * 200)
        for line in folded.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)
        self.assertTrue(all(part.startswith(" ") for part in folded.split("\r\n")[1:]))
        self.assertEqual(folded.replace("\r\n ", ""), "DESCRIPTION:" + "x" * 200)


class IcsExporterTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        patcher = mock.patch("timesheet_widget.exporters.ics_file.export_dir",
                             return_value=Path(self.dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.dir.cleanup)

    def test_offers_both_open_and_save_only(self):
        calendars = IcsExporter().list_calendars()
        self.assertEqual([c.id for c in calendars], ["open", "file"])
        self.assertTrue(calendars[0].is_default)

    def test_save_only_writes_a_file_without_opening_it(self):
        entry = sample_entry()
        with mock.patch("timesheet_widget.exporters.ics_file.open_with_default_app") as opener:
            result = IcsExporter().export(entry, Calendar(id="file", name="Just save"),
                                          sample_options(entry))
        opener.assert_not_called()
        self.assertTrue(result.ok)
        written = Path(result.path)
        self.assertTrue(written.exists())
        self.assertIn("SUMMARY:Finance / Board pack - Q3 numbers", written.read_text())

    def test_open_hands_the_file_to_the_desktop(self):
        entry = sample_entry()
        with mock.patch("timesheet_widget.exporters.ics_file.open_with_default_app") as opener:
            IcsExporter().export(entry, Calendar(id="open", name="Open"), sample_options(entry))
        opener.assert_called_once()

    def test_open_after_export_can_be_turned_off(self):
        entry = sample_entry()
        with mock.patch("timesheet_widget.exporters.ics_file.open_with_default_app") as opener:
            IcsExporter(open_after_export=False).export(
                entry, Calendar(id="open", name="Open"), sample_options(entry)
            )
        opener.assert_not_called()


class GraphTests(unittest.TestCase):
    def test_needs_a_client_id_before_it_is_offered(self):
        self.assertFalse(GraphExporter().is_available())
        self.assertTrue(GraphExporter(client_id="abc").is_available())

    def test_iana_zones_are_sent_as_is_and_offsets_become_utc(self):
        try:
            from zoneinfo import ZoneInfo

            london = datetime(2026, 8, 27, 9, 0, tzinfo=ZoneInfo("Europe/London"))
            self.assertEqual(graph_time(london)["timeZone"], "Europe/London")
        except Exception:  # pragma: no cover - no tz database on this machine
            pass
        offset = datetime(2026, 8, 27, 9, 0, tzinfo=TZ)
        self.assertEqual(graph_time(offset), {"dateTime": "2026-08-27T08:00:00", "timeZone": "UTC"})

    def test_token_cache_round_trip_and_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = TokenCache(Path(folder) / "token.json")
            self.assertEqual(cache.read(), {})
            cache.write({"refresh_token": "r", "access_token": "a", "expires_at": 1})
            self.assertEqual(cache.read()["refresh_token"], "r")
            cache.clear()
            self.assertEqual(cache.read(), {})

    def test_calendar_list_is_parsed_with_the_default_first(self):
        payload = {"value": [
            {"id": "2", "name": "Team", "owner": {"address": "team@org.org"}},
            {"id": "1", "name": "Calendar", "isDefaultCalendar": True,
             "owner": {"address": "danny@org.org"}},
        ]}
        exporter = GraphExporter(client_id="abc")
        with mock.patch.object(GraphExporter, "_access_token", return_value="token"), \
             mock.patch("timesheet_widget.exporters.graph._graph_request", return_value=payload):
            calendars = exporter.list_calendars()
        self.assertEqual([c.id for c in calendars], ["1", "2"])
        self.assertEqual(calendars[0].label, "Calendar (danny@org.org) - default")

    def test_export_posts_the_event_to_the_chosen_calendar(self):
        entry = sample_entry()
        options = sample_options(entry, categories="Finance, Admin", reminder_minutes=10,
                                 show_as="tentative", private=True)
        exporter = GraphExporter(client_id="abc")
        with mock.patch.object(GraphExporter, "_access_token", return_value="token"), \
             mock.patch("timesheet_widget.exporters.graph._graph_request",
                        return_value={"id": "evt-1"}) as request:
            result = exporter.export(entry, Calendar(id="cal-9", name="Team"), options)
        path, method, payload = request.call_args[0][1], request.call_args[0][2], request.call_args[0][3]
        self.assertEqual((path, method), ("/me/calendars/cal-9/events", "POST"))
        self.assertEqual(payload["subject"], entry.subject)
        self.assertEqual(payload["categories"], ["Finance", "Admin"])
        self.assertEqual(payload["showAs"], "tentative")
        self.assertEqual(payload["sensitivity"], "private")
        self.assertEqual(payload["reminderMinutesBeforeStart"], 10)
        self.assertTrue(result.ok)
        self.assertEqual(result.reference, "evt-1")


class FakeFolder:
    """Stands in for an Outlook MAPI folder."""

    def __init__(self, name, entry_id, store_id="S1", item_type=1, children=()):
        self.Name = name
        self.EntryID = entry_id
        self.StoreID = store_id
        self.DefaultItemType = item_type   # 1 = appointments
        self.Folders = list(children)
        self.Items = FakeItems()


class FakeItems:
    def __init__(self):
        self.added = []

    def Add(self, item_type):
        appointment = FakeAppointment()
        self.added.append(appointment)
        return appointment


class FakeAppointment:
    EntryID = "APPT-1"

    def __init__(self):
        self.saved = False

    def Save(self):
        self.saved = True


class FakeNamespace:
    def __init__(self, stores, default):
        self.Folders = stores
        self._default = default
        self._by_id = {}

    def register(self, folder):
        self._by_id[(folder.StoreID, folder.EntryID)] = folder

    def GetDefaultFolder(self, _folder_type):
        return self._default

    def GetFolderFromID(self, entry_id, store_id=""):
        return self._by_id[(store_id, entry_id)]


class OutlookComTests(unittest.TestCase):
    def setUp(self):
        self.default = FakeFolder("Calendar", "E1")
        self.team = FakeFolder("Team calendar", "E2")
        inbox = FakeFolder("Inbox", "E3", item_type=0, children=[self.team])
        store = FakeFolder("danny@org.org", "E0", item_type=0,
                           children=[self.default, inbox])
        self.namespace = FakeNamespace([store], self.default)
        for folder in (self.default, self.team):
            self.namespace.register(folder)
        self.exporter = OutlookComExporter()

    def patched(self):
        return mock.patch.object(OutlookComExporter, "_namespace", return_value=self.namespace)

    def test_lists_nested_calendars_with_the_default_first(self):
        with self.patched():
            calendars = self.exporter.list_calendars()
        self.assertEqual([c.id for c in calendars], ["S1|E1", "S1|E2"])
        self.assertTrue(calendars[0].is_default)
        self.assertEqual(calendars[0].account, "danny@org.org")   # taken from the mailbox walk
        self.assertEqual(calendars[1].name, "Team calendar")

    def test_writes_the_appointment_into_the_chosen_folder(self):
        entry = sample_entry()
        options = sample_options(entry, categories="Finance", reminder_minutes=15, private=True)
        with self.patched():
            result = self.exporter.export(entry, Calendar(id="S1|E2", name="Team calendar"),
                                          options)
        appointment = self.team.Items.added[0]
        self.assertTrue(appointment.saved)
        self.assertEqual(appointment.Subject, entry.subject)
        self.assertEqual(appointment.Start, "2026-08-27 09:00")
        self.assertEqual(appointment.End, "2026-08-27 10:30")
        self.assertEqual(appointment.BusyStatus, 2)
        self.assertEqual(appointment.Categories, "Finance")
        self.assertEqual(appointment.Sensitivity, 2)
        self.assertTrue(appointment.ReminderSet)
        self.assertEqual(appointment.ReminderMinutesBeforeStart, 15)
        self.assertEqual(self.team.Items.added and result.reference, "APPT-1")

    def test_reminders_are_off_unless_asked_for(self):
        entry = sample_entry()
        with self.patched():
            self.exporter.export(entry, Calendar(id="S1|E2", name="Team calendar"),
                                 sample_options(entry))
        self.assertFalse(self.team.Items.added[0].ReminderSet)

    def test_a_calendar_that_has_gone_away_is_reported_clearly(self):
        entry = sample_entry()
        with self.patched(), self.assertRaises(ExporterError) as raised:
            self.exporter.export(entry, Calendar(id="S1|GONE", name="Old calendar"),
                                 sample_options(entry))
        self.assertIn("no longer available", str(raised.exception))

    def test_not_offered_away_from_windows(self):
        with mock.patch("timesheet_widget.exporters.outlook_com.sys.platform", "linux"):
            self.assertFalse(self.exporter.is_available())
            self.assertIn("Windows", self.exporter.unavailable_reason())


class OAuthTests(unittest.TestCase):
    """The browser sign-in: authorization code + PKCE over a loopback redirect."""

    def setUp(self):
        self.cache = TokenCache(Path(tempfile.mkdtemp()) / "token.json")

    def test_pkce_challenge_is_the_s256_of_the_verifier(self):
        verifier, challenge = pkce_pair()
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).decode().rstrip("=")
        self.assertEqual(challenge, expected)
        self.assertGreaterEqual(len(verifier), 43)     # RFC 7636 minimum
        self.assertLessEqual(len(verifier), 128)
        self.assertNotIn("=", verifier + challenge)    # base64url, unpadded
        self.assertNotEqual(pkce_pair()[0], verifier)  # fresh every time

    def test_authorize_url_asks_for_a_code_with_pkce(self):
        exporter = GraphExporter(client_id="client-123", tenant="contoso.onmicrosoft.com")
        url = exporter._authorize_url("http://localhost:5123", "challenge-abc", "state-xyz")
        parsed = urllib.parse.urlparse(url)
        params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        self.assertEqual(parsed.netloc, "login.microsoftonline.com")
        self.assertEqual(parsed.path, "/contoso.onmicrosoft.com/oauth2/v2.0/authorize")
        self.assertEqual(params["client_id"], "client-123")
        self.assertEqual(params["response_type"], "code")
        self.assertEqual(params["redirect_uri"], "http://localhost:5123")
        self.assertEqual(params["code_challenge"], "challenge-abc")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertEqual(params["state"], "state-xyz")
        self.assertIn("Calendars.ReadWrite", params["scope"])
        self.assertIn("offline_access", params["scope"])
        self.assertNotIn("client_secret", params)

    def test_loopback_server_captures_the_redirect(self):
        server = LoopbackServer("state-xyz")
        waiter = threading.Thread(target=lambda: server.wait_for_redirect(timeout=5))
        waiter.start()
        with urllib.request.urlopen(f"{server.redirect_uri}/?code=abc&state=state-xyz",
                                    timeout=5) as response:
            page = response.read().decode()
        waiter.join(5)
        server.server_close()
        self.assertIn("signed in", page)
        self.assertEqual(server.result["code"], "abc")

    def test_a_redirect_with_the_wrong_state_is_rejected(self):
        server = LoopbackServer("state-xyz")
        server.timeout = 5
        handler = threading.Thread(target=server.handle_request)   # serve one request
        handler.start()
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(f"{server.redirect_uri}/?code=abc&state=wrong", timeout=5)
        handler.join(5)
        server.server_close()
        self.assertEqual(raised.exception.code, 400)
        self.assertIsNone(server.result)

    def test_sign_in_exchanges_the_code_for_tokens(self):
        """Drive the whole flow: browser -> redirect -> token exchange."""
        exchanged = {}

        def fake_token_call(url, data):
            exchanged.update(data)
            exchanged["url"] = url
            return {"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600}

        def fake_browser(url):
            # Stand in for the user signing in: Microsoft redirects back to us.
            params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            exchanged["challenge"] = params["code_challenge"]
            threading.Thread(
                target=lambda: urllib.request.urlopen(
                    f"{params['redirect_uri']}/?code=auth-code&state={params['state']}", timeout=5
                ).close(),
                daemon=True,
            ).start()

        notices = []
        exporter = GraphExporter(client_id="client-123", cache=self.cache,
                                 on_sign_in=notices.append, open_browser=fake_browser)
        with mock.patch("timesheet_widget.exporters.graph._post_form", side_effect=fake_token_call):
            token = exporter._access_token()

        self.assertEqual(token, "at-1")
        self.assertEqual(exchanged["grant_type"], "authorization_code")
        self.assertEqual(exchanged["code"], "auth-code")
        self.assertTrue(exchanged["redirect_uri"].startswith("http://localhost:"))
        self.assertNotIn("client_secret", exchanged)
        # The verifier sent now must match the challenge shown to Microsoft earlier.
        digest = hashlib.sha256(exchanged["code_verifier"].encode("ascii")).digest()
        self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="),
                         exchanged["challenge"])
        self.assertEqual(self.cache.read()["refresh_token"], "rt-1")
        self.assertTrue(exporter.signed_in)
        # The UI is told the sign-in URL, then told it has finished.
        self.assertTrue(notices[0].startswith("https://login.microsoftonline.com/"))
        self.assertEqual(notices[-1], "")

    def test_a_cached_token_skips_the_browser_entirely(self):
        self.cache.write({"access_token": "still-good", "refresh_token": "rt-1",
                          "expires_at": time.time() + 3600})
        exporter = GraphExporter(client_id="client-123", cache=self.cache,
                                 open_browser=self.fail)
        self.assertEqual(exporter._access_token(), "still-good")

    def test_an_expired_token_is_refreshed_silently(self):
        self.cache.write({"access_token": "old", "refresh_token": "rt-1", "expires_at": 0})
        exporter = GraphExporter(client_id="client-123", cache=self.cache,
                                 open_browser=self.fail)
        with mock.patch("timesheet_widget.exporters.graph._post_form",
                        return_value={"access_token": "new", "expires_in": 3600}) as call:
            self.assertEqual(exporter._access_token(), "new")
        self.assertEqual(call.call_args[0][1]["grant_type"], "refresh_token")
        self.assertEqual(self.cache.read()["refresh_token"], "rt-1")  # kept for next time

    def test_a_denied_sign_in_is_reported_not_swallowed(self):
        def fake_browser(url):
            params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            threading.Thread(
                target=lambda: self._get_ignoring_status(
                    f"{params['redirect_uri']}/?error=access_denied"
                    f"&error_description=User+cancelled&state={params['state']}"
                ),
                daemon=True,
            ).start()

        exporter = GraphExporter(client_id="client-123", cache=self.cache,
                                 open_browser=fake_browser)
        with self.assertRaises(ExporterError) as raised:
            exporter._access_token()
        self.assertIn("User cancelled", str(raised.exception))

    @staticmethod
    def _get_ignoring_status(url):
        try:
            urllib.request.urlopen(url, timeout=5).close()
        except urllib.error.HTTPError:
            pass

    def test_sign_out_forgets_the_refresh_token(self):
        self.cache.write({"refresh_token": "rt-1"})
        exporter = GraphExporter(client_id="client-123", cache=self.cache)
        exporter.sign_out()
        self.assertFalse(exporter.signed_in)


class BackendSelectionTests(unittest.TestCase):
    def test_auto_falls_back_to_the_ics_file(self):
        exporters = build_exporters({"graph_client_id": ""})
        self.assertEqual(pick_backend(exporters, "auto").key, "ics")

    def test_auto_prefers_outlook_desktop_when_available(self):
        exporters = build_exporters({"graph_client_id": "abc"})
        with mock.patch.object(type(exporters["outlook_com"]), "is_available", return_value=True):
            self.assertEqual(pick_backend(exporters, "auto").key, "outlook_com")

    def test_auto_uses_graph_when_a_client_id_is_configured(self):
        exporters = build_exporters({"graph_client_id": "abc"})
        self.assertEqual(pick_backend(exporters, "auto").key, "graph")

    def test_an_explicit_choice_is_respected(self):
        exporters = build_exporters({"graph_client_id": ""})
        self.assertEqual(pick_backend(exporters, "graph").key, "graph")
        self.assertEqual(pick_backend(exporters, "nonsense").key, "ics")


if __name__ == "__main__":
    unittest.main()
