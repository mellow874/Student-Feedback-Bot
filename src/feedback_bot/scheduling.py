"""Recurring class timetables. Pure -- no Discord, no database, no clock.

A rule says "Mon, Tue and Thu at 10:00, one hour long". What the bot needs from
that is the *end* of each class, because that is when the feedback window
opens. Everything here works in the academy's local timezone and hands back
UTC-aware datetimes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo

MAX_OCCURRENCES = 500


@dataclass(frozen=True, slots=True)
class ClassSlot:
    """One weekly class: a weekday, a local start time and a duration."""

    weekday: int  # Monday = 0, matching datetime.weekday()
    start_time: time
    duration_minutes: int = 60

    def __post_init__(self) -> None:
        if not 0 <= self.weekday <= 6:
            raise ValueError(f"weekday must be 0-6, got {self.weekday}")
        if self.duration_minutes <= 0:
            raise ValueError(f"duration_minutes must be positive, got {self.duration_minutes}")

    @property
    def duration(self) -> timedelta:
        return timedelta(minutes=self.duration_minutes)


def local_start_on(slot: ClassSlot, day: datetime, tz: tzinfo) -> datetime:
    """The local start datetime of this slot on the given day."""
    return datetime.combine(day.date(), slot.start_time, tzinfo=tz)


def occurrence_ends_between(
    slot: ClassSlot, tz: tzinfo, *, after: datetime, until: datetime
) -> list[datetime]:
    """End times (UTC) of every occurrence finishing in ``(after, until]``.

    ``after`` is exclusive so a class that has just been materialised is not
    produced twice; ``until`` is inclusive so the edge of the horizon is not
    skipped.
    """
    if until < after:
        return []

    # Widen by a day either side: a class starting Sunday 23:00 can end Monday,
    # so the calendar day of the start may fall outside the window.
    cursor = (after.astimezone(tz) - timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    last = until.astimezone(tz) + timedelta(days=1)

    ends: list[datetime] = []
    while cursor <= last and len(ends) < MAX_OCCURRENCES:
        if cursor.weekday() == slot.weekday:
            end = (local_start_on(slot, cursor, tz) + slot.duration).astimezone(UTC)
            if after < end <= until:
                ends.append(end)
        cursor += timedelta(days=1)
    return ends


def next_occurrence_end(slot: ClassSlot, tz: tzinfo, *, after: datetime) -> datetime:
    """When this slot next finishes, strictly after ``after``."""
    horizon = after + timedelta(days=8)
    ends = occurrence_ends_between(slot, tz, after=after, until=horizon)
    if not ends:  # pragma: no cover - an 8-day window always contains a weekday
        raise ValueError("no occurrence found within eight days")
    return ends[0]


def all_occurrence_ends(
    slots: Iterable[ClassSlot], tz: tzinfo, *, after: datetime, until: datetime
) -> list[tuple[ClassSlot, datetime]]:
    """Every (slot, end) pair in the window, ordered by end time."""
    pairs = [
        (slot, end)
        for slot in slots
        for end in occurrence_ends_between(slot, tz, after=after, until=until)
    ]
    return sorted(pairs, key=lambda pair: pair[1])


MAX_TITLE = 120


def session_title(base: str, end: datetime, tz: tzinfo) -> str:
    """Name a materialised session after its date, e.g. "Week 1 (Mon 14 Sep)"."""
    stamp = end.astimezone(tz).strftime("%a %d %b")
    suffix = f" ({stamp})"
    room = MAX_TITLE - len(suffix)
    return f"{base[:room].rstrip()}{suffix}"
