"""Recurrence maths: which weekly classes end when."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from feedback_bot.scheduling import (
    ClassSlot,
    all_occurrence_ends,
    next_occurrence_end,
    occurrence_ends_between,
    session_title,
)

SAST = ZoneInfo("Africa/Johannesburg")
MONDAY = datetime(2026, 9, 14, tzinfo=UTC)  # a Monday
TEN_AM = ClassSlot(weekday=0, start_time=time(10, 0), duration_minutes=60)


def local(end: datetime) -> str:
    return end.astimezone(SAST).strftime("%a %Y-%m-%d %H:%M")


def test_slot_validates_its_inputs():
    with pytest.raises(ValueError, match="weekday"):
        ClassSlot(weekday=7, start_time=time(10, 0))
    with pytest.raises(ValueError, match="duration"):
        ClassSlot(weekday=0, start_time=time(10, 0), duration_minutes=0)


def test_a_ten_am_class_ends_at_eleven_local_nine_utc():
    ends = occurrence_ends_between(
        TEN_AM, SAST, after=MONDAY - timedelta(days=1), until=MONDAY + timedelta(days=1)
    )
    assert len(ends) == 1
    assert local(ends[0]) == "Mon 2026-09-14 11:00"
    assert ends[0] == datetime(2026, 9, 14, 9, 0, tzinfo=UTC)


def test_only_the_matching_weekday_produces_occurrences():
    thursday = ClassSlot(weekday=3, start_time=time(10, 0))
    ends = occurrence_ends_between(thursday, SAST, after=MONDAY, until=MONDAY + timedelta(days=7))
    assert [local(end) for end in ends] == ["Thu 2026-09-17 11:00"]


def test_a_fortnight_window_yields_two_occurrences():
    ends = occurrence_ends_between(
        TEN_AM, SAST, after=MONDAY - timedelta(days=1), until=MONDAY + timedelta(days=14)
    )
    # The 28th's class ends at 09:00 UTC, past the midnight edge of the window.
    assert [local(end) for end in ends] == [
        "Mon 2026-09-14 11:00",
        "Mon 2026-09-21 11:00",
    ]


def test_the_window_is_open_at_the_start_and_closed_at_the_end():
    end = datetime(2026, 9, 14, 9, 0, tzinfo=UTC)
    # `after` is exclusive, so an occurrence exactly at `after` is not repeated.
    assert occurrence_ends_between(TEN_AM, SAST, after=end, until=end + timedelta(days=1)) == []
    # `until` is inclusive, so the edge of the horizon is not skipped.
    assert occurrence_ends_between(TEN_AM, SAST, after=end - timedelta(minutes=1), until=end) == [
        end
    ]


def test_a_class_starting_late_sunday_ends_on_monday():
    late = ClassSlot(weekday=6, start_time=time(23, 30), duration_minutes=60)
    ends = occurrence_ends_between(
        late, SAST, after=MONDAY - timedelta(days=2), until=MONDAY + timedelta(days=1)
    )
    assert [local(end) for end in ends] == ["Mon 2026-09-14 00:30"]


def test_empty_window_returns_nothing():
    assert occurrence_ends_between(TEN_AM, SAST, after=MONDAY, until=MONDAY) == []
    assert (
        occurrence_ends_between(TEN_AM, SAST, after=MONDAY, until=MONDAY - timedelta(days=1)) == []
    )


def test_cohorts_at_different_hours_do_not_collide():
    """Jan at 10:00, April at 11:00, June at 12:00 -- same day, three end times."""
    slots = [
        ClassSlot(weekday=0, start_time=time(hour, 0), duration_minutes=60) for hour in (10, 11, 12)
    ]
    pairs = all_occurrence_ends(
        slots, SAST, after=MONDAY - timedelta(days=1), until=MONDAY + timedelta(days=1)
    )
    assert [local(end) for _, end in pairs] == [
        "Mon 2026-09-14 11:00",
        "Mon 2026-09-14 12:00",
        "Mon 2026-09-14 13:00",
    ]


def test_next_occurrence_skips_forward_a_week_when_today_is_done():
    just_after = datetime(2026, 9, 14, 9, 1, tzinfo=UTC)
    assert local(next_occurrence_end(TEN_AM, SAST, after=just_after)) == "Mon 2026-09-21 11:00"


def test_session_titles_carry_the_date_and_stay_within_the_column():
    assert session_title("Week 1", datetime(2026, 9, 14, 9, 0, tzinfo=UTC), SAST) == (
        "Week 1 (Mon 14 Sep)"
    )
    assert len(session_title("x" * 200, datetime(2026, 9, 14, 9, 0, tzinfo=UTC), SAST)) <= 120
