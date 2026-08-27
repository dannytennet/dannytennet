"""Entry point: build the store, open the widget, run the Tk loop."""

from __future__ import annotations

import sys
from typing import Optional

from .storage import Store


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--version" in argv:
        from . import APP_NAME, __version__

        print(f"{APP_NAME} {__version__}")
        return 0
    try:
        from .ui.main_window import TimesheetWidget
    except ImportError as exc:  # pragma: no cover - depends on the Python build
        print(
            "Tkinter is not available in this Python installation.\n"
            "On Windows/macOS install Python from python.org; on Debian/Ubuntu run "
            "'sudo apt install python3-tk'.\n"
            f"({exc})",
            file=sys.stderr,
        )
        return 2
    widget = TimesheetWidget(Store())
    widget.mainloop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
