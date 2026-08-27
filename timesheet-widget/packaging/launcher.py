"""PyInstaller entry point.

The package uses relative imports, so the frozen app starts from this tiny
top-level script instead of running app.py directly.
"""

import sys

from timesheet_widget.app import main

sys.exit(main())
