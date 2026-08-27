"""Generate timesheet_widget/boq_tasks.py from a BOQ spreadsheet.

Usage:  python packaging/import_boq.py path/to/BOQ.xlsx

The sheet needs a header row containing "Claim Item" and "Description"
(a "Phase" column, if present, becomes the task's Outlook category).
Each data row becomes one selectable task named "Claim Item: Description".
Requires openpyxl (pip install openpyxl) - only for this script, not the app.
"""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parent.parent / "timesheet_widget" / "boq_tasks.py"

HEADER = '''"""The Bill of Quantities task list, generated - do not edit by hand.

Regenerate with:  python packaging/import_boq.py path/to/BOQ.xlsx
Each entry becomes a selectable task named "Claim Item: Description"; the
phase is carried as the task's Outlook category.
"""

TASKS = [
'''


def clean(value) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def main(path: str) -> None:
    sheet = openpyxl.load_workbook(path, data_only=True).active
    rows = sheet.iter_rows(values_only=True)

    header = None
    for row in rows:
        cells = [clean(cell).lower() for cell in row]
        if "claim item" in cells and "description" in cells:
            header = cells
            break
    if header is None:
        sys.exit("No header row with 'Claim Item' and 'Description' found.")
    item_col = header.index("claim item")
    desc_col = header.index("description")
    phase_col = header.index("phase") if "phase" in header else None

    tasks, seen = [], set()
    for row in rows:
        item = clean(row[item_col]) if len(row) > item_col else ""
        description = clean(row[desc_col]) if len(row) > desc_col else ""
        if not item or not description:
            continue
        name = f"{item}: {description}"
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        phase = clean(row[phase_col]) if phase_col is not None and len(row) > phase_col else ""
        tasks.append((name, phase))

    with OUT.open("w", encoding="utf-8") as out:
        out.write(HEADER)
        for name, phase in tasks:
            out.write(f"    {{'name': {name!r}, 'categories': {phase!r}}},\n")
        out.write("]\n")
    phases = sorted({phase for _, phase in tasks if phase})
    print(f"Wrote {len(tasks)} tasks across {len(phases)} phases to {OUT}")
    print("Phases:", ", ".join(phases))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
