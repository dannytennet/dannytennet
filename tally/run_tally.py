"""Entry point for a packaged build (PyInstaller) and for double-clicking.

Opens the review window, which also starts activity recording. The console
equivalent is ``tally review``.
"""

from datetime import date

from tally.ui.app import run

if __name__ == "__main__":
    raise SystemExit(run(date.today()))
