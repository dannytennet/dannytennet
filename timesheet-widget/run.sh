#!/usr/bin/env bash
# Start the Timesheet Widget on macOS or Linux.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m timesheet_widget "$@"
