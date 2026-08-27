#!/usr/bin/env bash
# Build the macOS app bundle and a drag-to-Applications DMG.
#
# Needs: Python 3.9+ (python.org build, which includes Tk).
# Run:   packaging/build-macos.sh
# Output: dist/TimesheetWidget-<version>.dmg

set -euo pipefail
cd "$(dirname "$0")/.."

echo "=== Installing build dependencies ==="
python3 -m pip install --upgrade pyinstaller pillow

echo "=== Drawing the icon ==="
python3 packaging/make_icon.py

# .icns is built from the png with Apple's own tools.
ICONSET=$(mktemp -d)/icon.iconset
mkdir -p "$ICONSET"
for size in 16 32 64 128 256 512; do
    sips -z $size $size assets/icon.png --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
    doubled=$((size * 2))
    sips -z $doubled $doubled assets/icon.png --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o assets/icon.icns

echo "=== Building the app (PyInstaller) ==="
python3 -m PyInstaller --noconfirm --clean packaging/timesheet_widget.spec

VERSION=$(python3 -c "from timesheet_widget import __version__; print(__version__)")
APP="dist/Timesheet Widget.app"
DMG="dist/TimesheetWidget-${VERSION}.dmg"

echo "=== Building the DMG ==="
STAGE=$(mktemp -d)
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -volname "Timesheet Widget" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

echo
echo "Done: $DMG"
echo "Note: the app is unsigned. On first open, right-click it and choose Open"
echo "(or allow it under System Settings > Privacy & Security)."
