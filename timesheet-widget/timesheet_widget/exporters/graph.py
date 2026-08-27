"""Microsoft Graph backend: works with Outlook/Microsoft 365 on any platform.

Signs in with OAuth 2.0 authorization code + PKCE - the flow Microsoft
recommends for desktop apps. The widget opens your browser at the Microsoft
sign-in page, and Microsoft redirects back to a short-lived local server on
127.0.0.1 that catches the authorization code. There is no client secret, no
embedded browser and no code to type; only a refresh token is kept, in the
user's data directory.

Only the standard library is used, so the widget stays dependency-free.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from ..models import TimeEntry
from ..util import data_dir, to_utc
from .base import Calendar, Exporter, ExporterError, ExportOptions, ExportResult

SCOPES = "offline_access Calendars.ReadWrite"
GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
SHOW_AS = {"busy": "busy", "free": "free", "tentative": "tentative", "oof": "oof"}
#: How long to wait for the user to finish signing in, in seconds.
SIGN_IN_TIMEOUT = 300

BROWSER_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Timesheet Widget</title></head>
<body style="font-family: system-ui, sans-serif; background:#1e2430; color:#eef2f8;
             display:flex; align-items:center; justify-content:center; height:100vh; margin:0">
  <div style="text-align:center">
    <h1 style="font-size:20px; margin:0 0 8px">{heading}</h1>
    <p style="color:#9aa8bd; margin:0">{message}</p>
  </div>
</body></html>"""


def _post_form(url: str, data: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(data).encode()
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode(errors="replace")
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            raise ExporterError(f"Microsoft sign-in failed ({exc.code}): {payload[:200]}") from exc
    except urllib.error.URLError as exc:
        raise ExporterError(f"Could not reach Microsoft sign-in: {exc.reason}") from exc


def _graph_request(token: str, path: str, method: str = "GET", payload: Optional[dict] = None) -> dict[str, Any]:
    url = path if path.startswith("http") else f"{GRAPH_ROOT}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        try:
            message = json.loads(detail)["error"]["message"]
        except Exception:
            message = detail[:200]
        raise ExporterError(f"Microsoft Graph error ({exc.code}): {message}") from exc
    except urllib.error.URLError as exc:
        raise ExporterError(f"Could not reach Microsoft Graph: {exc.reason}") from exc


class TokenCache:
    """Refresh token store, kept at 0600 in the user's data directory."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or data_dir() / "graph-token.json"

    def read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def write(self, data: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:  # pragma: no cover - platform dependent
            pass

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


def pkce_pair() -> tuple[str, str]:
    """A PKCE verifier and its S256 challenge (RFC 7636)."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


class _CallbackHandler(BaseHTTPRequestHandler):
    """Catches the one redirect Microsoft sends back after sign-in."""

    def do_GET(self) -> None:  # noqa: N802 - name fixed by BaseHTTPRequestHandler
        query = urllib.parse.urlparse(self.path).query
        params = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        server: "LoopbackServer" = self.server  # type: ignore[assignment]
        if params.get("state") != server.state:
            # Not the response we are waiting for - ignore it and keep listening.
            self._reply(400, "Sign-in could not be verified",
                        "The response did not match this sign-in attempt. Close this tab and "
                        "try again from the widget.")
            return
        server.result = params
        if "code" in params:
            self._reply(200, "You're signed in",
                        "Close this tab and go back to the Timesheet Widget.")
        else:
            self._reply(400, "Sign-in did not complete",
                        params.get("error_description", params.get("error", "No code returned.")))

    def _reply(self, status: int, heading: str, message: str) -> None:
        body = BROWSER_PAGE.format(heading=heading, message=message).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        """Keep the console quiet - this is a GUI app."""


class LoopbackServer(HTTPServer):
    """A single-use local web server that receives the OAuth redirect."""

    def __init__(self, state: str) -> None:
        super().__init__(("127.0.0.1", 0), _CallbackHandler)
        self.state = state
        self.result: Optional[dict[str, str]] = None

    @property
    def redirect_uri(self) -> str:
        return f"http://localhost:{self.server_port}"

    def wait_for_redirect(self, timeout: float = SIGN_IN_TIMEOUT) -> dict[str, str]:
        """Serve requests until the redirect arrives, or give up."""
        deadline = time.monotonic() + timeout
        self.timeout = 1
        while self.result is None and time.monotonic() < deadline:
            self.handle_request()
        if self.result is None:
            raise ExporterError("Sign-in timed out. Try the export again.")
        return self.result


class GraphExporter(Exporter):
    key = "graph"
    name = "Outlook / Microsoft 365 (online)"
    hint = "Signs in to your Microsoft account and writes the event to the calendar you select."

    def __init__(
        self,
        client_id: str = "",
        tenant: str = "common",
        on_sign_in: Optional[Callable[[str], None]] = None,
        cache: Optional[TokenCache] = None,
        open_browser: Callable[[str], Any] = webbrowser.open,
    ) -> None:
        self.client_id = client_id.strip()
        self.tenant = (tenant or "common").strip()
        #: Told the sign-in URL when a browser sign-in starts, so the UI can show
        #: it in case no browser opened, then told "" once the flow has finished.
        self.on_sign_in = on_sign_in
        self.cache = cache or TokenCache()
        self.open_browser = open_browser

    # ---------------------------------------------------------------- auth
    def is_available(self) -> bool:
        return bool(self.client_id)

    def unavailable_reason(self) -> str:
        return "Add your Microsoft app client id in Settings to use this backend."

    @property
    def signed_in(self) -> bool:
        return bool(self.cache.read().get("refresh_token"))

    def sign_out(self) -> None:
        self.cache.clear()

    def _endpoint(self, name: str) -> str:
        return f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/{name}"

    def _access_token(self) -> str:
        if not self.client_id:
            raise ExporterError(self.unavailable_reason())
        cached = self.cache.read()
        expires = cached.get("expires_at", 0)
        if cached.get("access_token") and expires - 120 > time.time():
            return cached["access_token"]
        if cached.get("refresh_token"):
            refreshed = _post_form(
                self._endpoint("token"),
                {
                    "client_id": self.client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": cached["refresh_token"],
                    "scope": SCOPES,
                },
            )
            if "access_token" in refreshed:
                return self._store(refreshed)
            self.cache.clear()
        return self._browser_sign_in()

    def _store(self, token: dict[str, Any]) -> str:
        data = {
            "access_token": token["access_token"],
            "refresh_token": token.get("refresh_token", self.cache.read().get("refresh_token", "")),
            "expires_at": time.time() + int(token.get("expires_in", 3600)),
        }
        self.cache.write(data)
        return data["access_token"]

    def _browser_sign_in(self) -> str:
        """Authorization code + PKCE against a loopback redirect."""
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        try:
            server = LoopbackServer(state)
        except OSError as exc:
            raise ExporterError(
                f"Could not open a local port to receive the Microsoft sign-in ({exc})."
            ) from exc
        try:
            url = self._authorize_url(server.redirect_uri, challenge, state)
            if self.on_sign_in:
                self.on_sign_in(url)
            try:
                self.open_browser(url)
            except Exception:  # pragma: no cover - no browser on this desktop
                pass  # the UI shows the URL, so the user can still open it by hand
            response = server.wait_for_redirect()
        finally:
            server.server_close()
            if self.on_sign_in:
                self.on_sign_in("")

        if "code" not in response:
            raise ExporterError(
                response.get("error_description")
                or response.get("error")
                or "Microsoft did not return an authorization code."
            )
        token = _post_form(
            self._endpoint("token"),
            {
                "client_id": self.client_id,
                "grant_type": "authorization_code",
                "code": response["code"],
                "redirect_uri": server.redirect_uri,
                "code_verifier": verifier,
                "scope": SCOPES,
            },
        )
        if "access_token" not in token:
            raise ExporterError(token.get("error_description", "Microsoft sign-in failed."))
        return self._store(token)

    def _authorize_url(self, redirect_uri: str, challenge: str, state: str) -> str:
        query = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "response_mode": "query",
                "scope": SCOPES,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        return f"{self._endpoint('authorize')}?{query}"

    # ------------------------------------------------------------ calendars
    def list_calendars(self) -> list[Calendar]:
        token = self._access_token()
        payload = _graph_request(token, "/me/calendars?$select=id,name,isDefaultCalendar,owner&$top=100")
        calendars = []
        for item in payload.get("value", []):
            owner = (item.get("owner") or {}).get("address", "")
            calendars.append(
                Calendar(
                    id=item["id"],
                    name=item.get("name", "Calendar"),
                    account=owner,
                    is_default=bool(item.get("isDefaultCalendar")),
                )
            )
        calendars.sort(key=lambda c: (not c.is_default, c.name.lower()))
        return calendars

    # --------------------------------------------------------------- export
    def export(self, entry: TimeEntry, calendar: Calendar, options: ExportOptions) -> ExportResult:
        token = self._access_token()
        event: dict[str, Any] = {
            "subject": options.subject,
            "body": {"contentType": "text", "content": options.body},
            "start": graph_time(options.start),
            "end": graph_time(options.end),
            "showAs": SHOW_AS.get(options.show_as, "busy"),
            "sensitivity": "private" if options.private else "normal",
            "isReminderOn": options.reminder_minutes is not None,
        }
        if options.reminder_minutes is not None:
            event["reminderMinutesBeforeStart"] = int(options.reminder_minutes)
        if options.categories:
            event["categories"] = [c.strip() for c in options.categories.split(",") if c.strip()]
        created = _graph_request(token, f"/me/calendars/{calendar.id}/events", "POST", event)
        return ExportResult(
            ok=True,
            message=f"Added to '{calendar.name}' in Outlook.",
            reference=created.get("id", ""),
            calendar_name=calendar.label,
        )


def graph_time(when: datetime) -> dict[str, str]:
    """Format a datetime the way Graph wants it.

    Modern tenants accept IANA zone names, which ``zoneinfo`` gives us; when the
    local zone is a plain UTC offset we convert to UTC instead, which every
    tenant accepts.
    """
    zone = getattr(when.tzinfo, "key", None)
    if zone:
        return {"dateTime": when.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": zone}
    return {"dateTime": to_utc(when).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}
