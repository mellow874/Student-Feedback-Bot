"""CSV export, including the anonymity guarantee."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime

from feedback_bot.exporting import ANONYMISED, CSV_HEADER, ExportRow, build_csv, export_filename

WHEN = datetime(2026, 9, 12, 15, 30, tzinfo=UTC)


def row(**overrides) -> ExportRow:
    defaults = {
        "session_id": 1,
        "session_title": "Intro to asyncio",
        "module": "Async Python",
        "mentor": "Mentor M",
        "cohort": "Cohort 7",
        "scheduled_end": WHEN,
        "anonymous": False,
        "rating": 9,
        "submitted_at": WHEN,
        "comment": "Loved it",
        "student_display_name": "Ada",
        "student_discord_id": 4242,
    }
    return ExportRow(**{**defaults, **overrides})


def parse(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def test_header_is_written_even_with_no_rows():
    assert build_csv([]).strip().split(",") == list(CSV_HEADER)


def test_identified_rows_include_the_student():
    record = parse(build_csv([row()]))[0]
    assert record["student_display_name"] == "Ada"
    assert record["student_discord_id"] == "4242"
    assert record["anonymous"] == "false"


def test_anonymous_rows_never_carry_identity():
    # Even if identity is passed in, the builder masks it.
    record = parse(
        build_csv([row(anonymous=True, student_display_name="Ada", student_discord_id=4242)])
    )[0]
    assert record["student_display_name"] == ANONYMISED
    assert record["student_discord_id"] == ANONYMISED
    assert "Ada" not in build_csv([row(anonymous=True)])
    assert "4242" not in build_csv([row(anonymous=True)])


def test_comments_with_commas_and_quotes_survive_a_round_trip():
    text = 'Great, "really" great\nsecond line'
    record = parse(build_csv([row(comment=text)]))[0]
    assert record["comment"] == text


def test_missing_comment_becomes_empty_string():
    assert parse(build_csv([row(comment=None)]))[0]["comment"] == ""


def test_filename_is_slugified():
    assert export_filename("Cohort 7 / Feb", WHEN) == "feedback-cohort-7-feb-20260912-1530.csv"
