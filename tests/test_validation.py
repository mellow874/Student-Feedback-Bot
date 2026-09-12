"""Modal and option parsing."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from feedback_bot.validation import (
    ValidationError,
    clean_comment,
    clean_title,
    parse_date,
    parse_datetime,
    parse_rating,
)

SAST = ZoneInfo("Africa/Johannesburg")


@pytest.mark.parametrize(("raw", "expected"), [("0", 0), ("7", 7), ("10", 10), (" 9 ", 9)])
def test_parse_rating_accepts_whole_numbers_in_range(raw, expected):
    assert parse_rating(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "abc", "7.5", "9,5", "eleven", "-", "1 0"])
def test_parse_rating_rejects_non_integers(raw):
    with pytest.raises(ValidationError) as excinfo:
        parse_rating(raw)
    assert "between 0 and 10" in str(excinfo.value)


@pytest.mark.parametrize("raw", ["11", "-1", "99", "100"])
def test_parse_rating_rejects_out_of_range(raw):
    with pytest.raises(ValidationError, match="between 0 and 10"):
        parse_rating(raw)


def test_clean_comment_normalises_blank_to_none():
    assert clean_comment(None) is None
    assert clean_comment("   ") is None
    assert clean_comment("  good session  ") == "good session"


def test_clean_comment_enforces_1000_characters():
    assert len(clean_comment("x" * 1000)) == 1000
    with pytest.raises(ValidationError, match="maximum is 1000"):
        clean_comment("x" * 1001)


def test_clean_title_collapses_whitespace_and_limits_length():
    assert clean_title("  Intro   to  asyncio ") == "Intro to asyncio"
    with pytest.raises(ValidationError, match="cannot be empty"):
        clean_title("   ")
    with pytest.raises(ValidationError, match="maximum is 120"):
        clean_title("x" * 121)


def test_parse_datetime_is_interpreted_in_academy_time():
    parsed = parse_datetime("2026-09-15 16:30", SAST)
    assert parsed == datetime(2026, 9, 15, 16, 30, tzinfo=SAST)
    assert parsed.utcoffset().total_seconds() == 2 * 3600


@pytest.mark.parametrize("raw", ["2026-09-15T16:30", "2026-09-15 16:30:00", "2026-09-15T16:30:00"])
def test_parse_datetime_accepts_iso_variants(raw):
    assert parse_datetime(raw, SAST).hour == 16


@pytest.mark.parametrize("raw", ["15/09/2026", "tomorrow", "2026-13-01 10:00", ""])
def test_parse_datetime_rejects_junk(raw):
    with pytest.raises(ValidationError, match="not a valid time"):
        parse_datetime(raw, SAST)


def test_parse_date_defaults_to_midnight_local():
    assert parse_date("2026-09-15", SAST) == datetime(2026, 9, 15, 0, 0, tzinfo=SAST)
