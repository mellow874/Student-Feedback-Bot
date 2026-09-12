"""CSV export construction. Pure -- no Discord, no database."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

CSV_HEADER = (
    "session_id",
    "session_title",
    "module",
    "mentor",
    "cohort",
    "scheduled_end",
    "anonymous",
    "student_display_name",
    "student_discord_id",
    "rating",
    "comment",
    "submitted_at",
)

ANONYMISED = "anonymous"


@dataclass(frozen=True, slots=True)
class ExportRow:
    """One feedback response, flattened for export."""

    session_id: int
    session_title: str
    module: str
    mentor: str
    cohort: str
    scheduled_end: datetime
    anonymous: bool
    rating: int
    submitted_at: datetime
    comment: str | None = None
    student_display_name: str | None = None
    student_discord_id: int | None = None


def build_csv(rows: Sequence[ExportRow]) -> str:
    """Render rows as RFC 4180 CSV.

    Rows from anonymous sessions never carry student identity: both identity
    columns are replaced with "anonymous" regardless of what the caller passed.
    """
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL)
    writer.writerow(CSV_HEADER)
    for row in rows:
        if row.anonymous:
            display_name: str = ANONYMISED
            discord_id: str = ANONYMISED
        else:
            display_name = row.student_display_name or ""
            discord_id = "" if row.student_discord_id is None else str(row.student_discord_id)
        writer.writerow(
            (
                row.session_id,
                row.session_title,
                row.module,
                row.mentor,
                row.cohort,
                row.scheduled_end.isoformat(),
                "true" if row.anonymous else "false",
                display_name,
                discord_id,
                row.rating,
                row.comment or "",
                row.submitted_at.isoformat(),
            )
        )
    return buffer.getvalue()


def export_filename(cohort_name: str, generated_at: datetime) -> str:
    """Build a safe attachment filename for a cohort export."""
    slug = re.sub(r"[^a-z0-9]+", "-", cohort_name.lower()).strip("-") or "cohort"
    return f"feedback-{slug}-{generated_at:%Y%m%d-%H%M}.csv"
