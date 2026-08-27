"""Foreground-window sampler for Windows.

Deliberately built on ctypes against user32/kernel32 rather than pywin32, so
tracking works from a plain ``pip install`` with nothing to compile. The only
Win32 calls used are the documented, non-privileged ones:

    GetForegroundWindow      which window has focus
    GetWindowTextW           its title bar
    GetWindowThreadProcessId owning process
    QueryFullProcessImageName the executable path
    GetLastInputInfo         seconds since the last keystroke or mouse move

No keystrokes are captured, no screen contents are read, and nothing leaves
the machine. On a non-Windows platform the module imports cleanly and
``ForegroundSampler.available`` is False, which keeps the rest of the app
testable anywhere.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
from ctypes import wintypes
from datetime import datetime, timezone
from typing import Callable

from ..models import ActivitySample

IS_WINDOWS = sys.platform == "win32"

# Office and similar apps put the document in the title as "Name - App".
# Splitting on the last " - " recovers the document for the common cases.
_TITLE_DOC = re.compile(r"^(?P<doc>.+?)\s+[-–]\s+(?P<app>[^-–]+)$")
_BROWSER_EXES = {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe"}


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class ForegroundSampler:
    """Reads the current foreground window. One call = one sample."""

    def __init__(self, app_names: dict[str, str] | None = None):
        self.app_names = {k.lower(): v for k, v in (app_names or {}).items()}
        self.available = IS_WINDOWS
        if IS_WINDOWS:
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    # ------------------------------------------------------------------ win32

    def _idle_seconds(self) -> float:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(info)
        if not self._user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        millis = self._kernel32.GetTickCount() - info.dwTime
        return max(0.0, millis / 1000.0)

    def _window_title(self, hwnd) -> str:
        length = self._user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        self._user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def _process_path(self, hwnd) -> str:
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = self._kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value
        )
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if self._kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)
            ):
                return buf.value
            return ""
        finally:
            self._kernel32.CloseHandle(handle)

    # ----------------------------------------------------------------- public

    def friendly_name(self, exe: str) -> str:
        name = self.app_names.get(exe.lower())
        if name:
            return name
        return os.path.splitext(exe)[0].replace("_", " ").title()

    def parse_document(self, title: str, exe: str) -> str | None:
        """Best-effort document name from a window title.

        Browsers are excluded: their title is a page name, not a document, and
        treating it as one produces meaningless 'documents' in the timesheet.
        """
        if exe.lower() in _BROWSER_EXES or not title:
            return None
        m = _TITLE_DOC.match(title.strip())
        if not m:
            return None
        doc = m.group("doc").strip()
        # Office marks unsaved work with a leading bullet or trailing marker.
        doc = doc.lstrip("• *").strip()
        return doc or None

    def sample(self) -> ActivitySample | None:
        """Take one reading, or None if there is no usable foreground window."""
        if not self.available:
            return None
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return None
        title = self._window_title(hwnd)
        path = self._process_path(hwnd)
        exe = os.path.basename(path) if path else "unknown.exe"
        return ActivitySample(
            ts=datetime.now(timezone.utc),
            app=self.friendly_name(exe),
            exe=exe,
            window_title=title,
            document=self.parse_document(title, exe),
            url=None,
            idle_seconds=self._idle_seconds(),
        )


class ActivityRecorder:
    """Background thread that samples on an interval and writes to the store."""

    def __init__(
        self,
        store,
        sampler: ForegroundSampler,
        redactor,
        poll_seconds: int = 15,
        on_sample: Callable[[ActivitySample], None] | None = None,
    ):
        self.store = store
        self.sampler = sampler
        self.redactor = redactor
        self.poll_seconds = poll_seconds
        self.on_sample = on_sample
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_sample: ActivitySample | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="tally-recorder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=self.poll_seconds + 2)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def wait(self, seconds: float) -> bool:
        """Block for up to ``seconds``. Returns True if the recorder stopped."""
        return self._stop.wait(seconds)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                sample = self.sampler.sample()
                if sample and not self.redactor.should_drop(sample):
                    sample = self.redactor.apply(sample)
                    self.store.add_sample(sample)
                    self.last_sample = sample
                    if self.on_sample:
                        self.on_sample(sample)
            except Exception:
                # A sampling failure must never take the recorder down; the
                # next tick usually succeeds (window closing mid-read, etc).
                pass
            self._stop.wait(self.poll_seconds)
