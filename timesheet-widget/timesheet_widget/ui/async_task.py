"""Run slow calendar calls off the Tk main loop without freezing the widget."""

from __future__ import annotations

import queue
import sys
import threading
from typing import Any, Callable, Optional


def run_async(
    widget,
    work: Callable[[], Any],
    on_success: Callable[[Any], None],
    on_error: Optional[Callable[[Exception], None]] = None,
    poll_ms: int = 60,
) -> None:
    """Run ``work`` on a worker thread and deliver the result on the Tk thread."""
    results: "queue.Queue[tuple[str, Any]]" = queue.Queue(maxsize=1)

    def worker() -> None:
        com_ready = False
        if sys.platform.startswith("win"):
            # Outlook COM objects must be created on an initialised thread.
            try:
                import pythoncom  # type: ignore

                pythoncom.CoInitialize()
                com_ready = True
            except Exception:
                com_ready = False
        try:
            results.put(("ok", work()))
        except Exception as exc:  # surfaced to the caller on the UI thread
            results.put(("error", exc))
        finally:
            if com_ready:  # pragma: no cover - Windows only
                try:
                    import pythoncom  # type: ignore

                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    def poll() -> None:
        try:
            if not widget.winfo_exists():
                return
        except Exception:
            return  # the window went away while the worker was running
        try:
            status, payload = results.get_nowait()
        except queue.Empty:
            widget.after(poll_ms, poll)
            return
        if status == "ok":
            on_success(payload)
        elif on_error is not None:
            on_error(payload)
        else:
            raise payload

    threading.Thread(target=worker, daemon=True).start()
    widget.after(poll_ms, poll)
