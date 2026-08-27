"""Microsoft Graph backend: works with Outlook/Microsoft 365 on any platform.

Uses the OAuth device-code flow (no client secret, no embedded browser) and
caches the refresh token in the user's data directory. Set a client id in
Settings first - see README for the two-minute app registration.

Only the standard library is used, so the widget stays dependency-free.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from ..models import TimeEntry
from ..util import data_dir, to_utc
from .base import Calendar, Exporter, ExporterError, ExportOptions, ExportResult

SCOPES = "offline_access Calendars.ReadWrite"
GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
SHOW_AS = {"busy": "busy", "free": "free", "tentative": "tentative", "oof": "oof"}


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


class GraphExporter(Exporter):
    key = "graph"
    name = "Outlook / Microsoft 365 (online)"
    hint = "Signs in to your Microsoft account and writes the event to the calendar you select."

    def __init__(
        self,
        client_id: str = "",
        tenant: str = "common",
        prompt_device_code: Optional[Callable[[str, str], None]] = None,
        cache: Optional[TokenCache] = None,
    ) -> None:
        self.client_id = client_id.strip()
        self.tenant = (tenant or "common").strip()
        self.prompt_device_code = prompt_device_code
        self.cache = cache or TokenCache()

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
        return self._device_code_flow()

    def _store(self, token: dict[str, Any]) -> str:
        data = {
            "access_token": token["access_token"],
            "refresh_token": token.get("refresh_token", self.cache.read().get("refresh_token", "")),
            "expires_at": time.time() + int(token.get("expires_in", 3600)),
        }
        self.cache.write(data)
        return data["access_token"]

    def _device_code_flow(self) -> str:
        started = _post_form(
            self._endpoint("devicecode"),
            {"client_id": self.client_id, "scope": SCOPES},
        )
        if "device_code" not in started:
            raise ExporterError(started.get("error_description", "Could not start Microsoft sign-in."))
        if self.prompt_device_code:
            self.prompt_device_code(started["verification_uri"], started["user_code"])
        interval = int(started.get("interval", 5))
        deadline = time.time() + int(started.get("expires_in", 900))
        while time.time() < deadline:
            time.sleep(interval)
            polled = _post_form(
                self._endpoint("token"),
                {
                    "client_id": self.client_id,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": started["device_code"],
                },
            )
            if "access_token" in polled:
                return self._store(polled)
            error = polled.get("error", "")
            if error == "authorization_pending":
                continue
            if error == "slow_down":
                interval += 5
                continue
            raise ExporterError(polled.get("error_description", f"Sign-in failed: {error}"))
        raise ExporterError("Sign-in timed out. Try again.")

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
