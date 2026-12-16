"""Excel and CSV exports of job search results.

* CSV is written as UTF-8 with a BOM so Excel shows Indian city names and symbols correctly.
* Excel gets a "Jobs" sheet (bold frozen header, filters, sized columns, clickable apply links) and an
  "Export info" sheet recording the filters used and when the export was made.
Values are exported as stored: nothing is filled in for missing data (empty cell = not published).
"""

from __future__ import annotations

import io
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from database.search import JobFilters, JobRow

COLUMNS = [
    ("Company", lambda r: r.company),
    ("Job Title", lambda r: r.title),
    ("Job ID", lambda r: r.source_job_id),
    ("Location", lambda r: r.location),
    ("City", lambda r: r.city),
    ("State", lambda r: r.state),
    ("Country", lambda r: r.country),
    ("Remote", lambda r: {True: "Yes", False: "No"}.get(r.is_remote, "")),
    ("Experience Level", lambda r: r.experience_level),
    ("Experience Required", lambda r: r.experience_required),
    ("Category", lambda r: r.job_category),
    ("All Categories", lambda r: ", ".join(r.job_categories)),
    ("Required Skills", lambda r: ", ".join(r.required_skills)),
    ("Preferred Skills", lambda r: ", ".join(r.preferred_skills)),
    ("Education", lambda r: r.education),
    ("Employment Type", lambda r: r.employment_type),
    ("Date Posted", lambda r: r.date_posted),
    ("Application Deadline", lambda r: r.application_deadline),
    ("First Discovered", lambda r: _naive(r.first_discovered_at)),
    ("Last Checked", lambda r: _naive(r.last_checked_at)),
    ("Last Changed", lambda r: _naive(r.last_modified_at)),
    ("Status", lambda r: r.status),
    ("Closed At", lambda r: _naive(r.closed_at)),
    ("Initial Import", lambda r: "Yes" if r.baseline else ""),
    ("Probable Duplicate", lambda r: "Yes" if r.duplicate_of_id else ""),
    ("Apply URL", lambda r: r.apply_url),
]
WIDTHS = {"Job Title": 50, "Location": 30, "Required Skills": 40, "Preferred Skills": 30, "Apply URL": 60,
          "All Categories": 30, "Company": 16, "Education": 25}


def _naive(value: datetime | None) -> datetime | None:
    """Excel cannot store time zones: export UTC times as naive UTC (the header says so)."""
    if value is None:
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def to_dataframe(rows: Iterable[JobRow]) -> pd.DataFrame:
    data = [{name: getter(row) for name, getter in COLUMNS} for row in rows]
    frame = pd.DataFrame(data, columns=[name for name, _ in COLUMNS])
    return frame.rename(columns={c: f"{c} (UTC)" for c in ("First Discovered", "Last Checked", "Last Changed", "Closed At")})


def to_csv_bytes(rows: Iterable[JobRow]) -> bytes:
    return to_dataframe(rows).to_csv(index=False).encode("utf-8-sig")


def _describe(filters: JobFilters | None) -> list[tuple[str, str]]:
    if filters is None:
        return []
    items = []
    for key, value in asdict(filters).items():
        if value in (None, "", (), [], False) or key in ("limit",):
            continue
        items.append((key, ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)))
    return items


def to_excel_bytes(rows: Iterable[JobRow], filters: JobFilters | None = None,
                   now: datetime | None = None) -> bytes:
    frame = to_dataframe(rows)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name="Jobs", index=False)
        sheet = writer.sheets["Jobs"]
        sheet.freeze_panes = "C2"
        if len(frame):
            sheet.auto_filter.ref = sheet.dimensions
        for index, name in enumerate(frame.columns, start=1):
            letter = get_column_letter(index)
            sheet[f"{letter}1"].font = Font(bold=True)
            sheet.column_dimensions[letter].width = WIDTHS.get(name, max(12, min(24, len(name) + 4)))
            if name.endswith("(UTC)") or name in ("Date Posted", "Application Deadline"):
                fmt = "yyyy-mm-dd hh:mm" if name.endswith("(UTC)") else "yyyy-mm-dd"
                for cell in sheet[letter][1:]:
                    cell.number_format = fmt
        url_col = get_column_letter(list(frame.columns).index("Apply URL") + 1)
        for cell in sheet[url_col][1:]:
            if isinstance(cell.value, str) and cell.value.startswith("http"):
                cell.hyperlink = cell.value
                cell.font = Font(color="0563C1", underline="single")

        info = pd.DataFrame(
            [("Exported at (UTC)", (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M")),
             ("Jobs", str(len(frame))),
             ("Note", "Empty cells mean the company did not publish that value."),
             *_describe(filters)],
            columns=["Item", "Value"],
        )
        info.to_excel(writer, sheet_name="Export info", index=False)
        writer.sheets["Export info"].column_dimensions["A"].width = 22
        writer.sheets["Export info"].column_dimensions["B"].width = 70
    return buffer.getvalue()


def export_file(rows: list[JobRow], path: Path, filters: JobFilters | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".csv":
        path.write_bytes(to_csv_bytes(rows))
    elif path.suffix.lower() == ".xlsx":
        path.write_bytes(to_excel_bytes(rows, filters))
    else:
        raise ValueError("export path must end in .csv or .xlsx")
    return path
