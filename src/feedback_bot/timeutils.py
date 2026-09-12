"""Timezone helpers. Pure -- no Discord, no database.

PostgreSQL ``TIMESTAMPTZ`` gives back aware datetimes, but not every backend
does (SQLite drops the offset entirely). Every value read from the database is
normalised through :func:`ensure_aware` before it is compared with "now", so a
comparison can never raise "can't compare offset-naive and offset-aware".
"""

from __future__ import annotations

from datetime import UTC, datetime, tzinfo


def now_utc() -> datetime:
    """The current moment, timezone-aware, in UTC."""
    return datetime.now(UTC)


def ensure_aware(value: datetime, *, assume: tzinfo = UTC) -> datetime:
    """Attach ``assume`` to a naive datetime; leave aware values untouched."""
    if value.tzinfo is None:
        return value.replace(tzinfo=assume)
    return value


def ensure_aware_optional(value: datetime | None, *, assume: tzinfo = UTC) -> datetime | None:
    """:func:`ensure_aware`, tolerating ``None``."""
    return None if value is None else ensure_aware(value, assume=assume)
