# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build for the Timesheet Widget.

Run from the project root:  pyinstaller packaging/timesheet_widget.spec
Produces dist/Timesheet Widget/ (one folder, ready for the installer).
"""

import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent          # SPECPATH is packaging/; the project root is above it
sys.path.insert(0, str(ROOT))
from timesheet_widget import APP_NAME, __version__  # noqa: E402

WINDOWS = sys.platform.startswith("win")
MACOS = sys.platform == "darwin"

# pywin32's COM machinery is loaded dynamically, so name it explicitly.
hidden = ["win32com", "win32com.client", "pythoncom", "pywintypes", "win32timezone"] if WINDOWS else []
icon = str(ROOT / "assets" / ("icon.icns" if MACOS else "icon.ico")) if (WINDOWS or MACOS) else None

analysis = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    hiddenimports=hidden,
    excludes=["unittest", "pydoc", "test"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    exclude_binaries=True,
    name=APP_NAME,
    console=False,                    # a GUI app: no console window
    icon=icon,
)
collected = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    name=APP_NAME,
)

if MACOS:
    app = BUNDLE(
        collected,
        name=f"{APP_NAME}.app",
        icon=icon,
        bundle_identifier="com.dannytennet.timesheet-widget",
        version=__version__,
        info_plist={
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.productivity",
        },
    )
