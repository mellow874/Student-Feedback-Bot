"""Input parsing and validation. Pure -- no Discord, no database."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time
from zoneinfo import ZoneInfo

from feedback_bot.analytics.nps import MAX_RATING, MIN_RATING

MAX_COMMENT_LENGTH = 1000
MAX_TITLE_LENGTH = 120
MAX_NAME_LENGTH = 80

_ACCEPTED_TIME_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
)


class ValidationError(ValueError):
    """Raised when user input cannot be accepted; the message is user-facing."""


def parse_rating(raw: str) -> int:
    """Parse a modal rating field into an integer 0-10.

    Rejects blanks, decimals, out-of-range values and anything non-numeric with
    a message that can be shown straight back to the student.
    """
    text = raw.strip()
    if not text:
        raise ValidationError("Please enter a rating between 0 and 10.")
    try:
        value = int(text)
    except ValueError:
        raise ValidationError(
            f"`{text}` is not a whole number. Please enter a rating between 0 and 10."
        ) from None
    if not MIN_RATING <= value <= MAX_RATING:
        raise ValidationError(f"`{value}` is out of range. Please enter a rating between 0 and 10.")
    return value


def clean_comment(raw: str | None) -> str | None:
    """Normalise an optional comment, enforcing the 1000-character limit."""
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    if len(text) > MAX_COMMENT_LENGTH:
        raise ValidationError(
            f"Your comment is {len(text)} characters; the maximum is {MAX_COMMENT_LENGTH}."
        )
    return text


def clean_title(raw: str, *, field: str = "Title", limit: int = MAX_TITLE_LENGTH) -> str:
    """Trim and length-check a free-text name/title field."""
    text = " ".join(raw.split())
    if not text:
        raise ValidationError(f"{field} cannot be empty.")
    if len(text) > limit:
        raise ValidationError(f"{field} is {len(text)} characters; the maximum is {limit}.")
    return text


def parse_datetime(raw: str, tz: ZoneInfo) -> datetime:
    """Parse an operator-supplied local time into an aware UTC-comparable datetime.

    Accepts ``YYYY-MM-DD HH:MM`` (and the ISO ``T`` variant, optionally with
    seconds), interpreted in the bot's configured timezone.
    """
    text = raw.strip()
    for fmt in _ACCEPTED_TIME_FORMATS:
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return naive.replace(tzinfo=tz)
    raise ValidationError(
        f"`{raw}` is not a valid time. Use `YYYY-MM-DD HH:MM` "
        f"(for example `2026-09-15 16:30`), in {tz.key} time."
    )


def parse_date(raw: str, tz: ZoneInfo) -> datetime:
    """Parse ``YYYY-MM-DD`` (midnight local) or a full datetime."""
    text = raw.strip()
    try:
        naive = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return parse_datetime(text, tz)
    return naive.replace(tzinfo=tz)


WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY_ALIASES = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "weds": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}
MAX_DURATION_MINUTES = 12 * 60


def parse_weekdays(raw: str) -> tuple[int, ...]:
    """Parse ``mon,tue,thu`` into Python weekday numbers (Monday = 0).

    Accepts any separator mix of commas and spaces, full or short names, in any
    case. Duplicates collapse; the result is sorted so Tuesday always follows
    Monday no matter how it was typed.
    """
    tokens = [token for token in raw.replace(",", " ").split() if token]
    if not tokens:
        raise ValidationError("Pick at least one day, e.g. `mon,tue,thu`.")
    days: set[int] = set()
    for token in tokens:
        key = token.strip().lower()
        if key not in _WEEKDAY_ALIASES:
            raise ValidationError(
                f"`{token}` isn't a day. Use names like `mon,tue,thu` "
                "(or `monday, tuesday, thursday`)."
            )
        days.add(_WEEKDAY_ALIASES[key])
    return tuple(sorted(days))


def format_weekdays(days: Sequence[int]) -> str:
    """Render weekday numbers back as ``Mon, Tue, Thu``."""
    return ", ".join(WEEKDAY_NAMES[day].capitalize() for day in sorted(days))


def parse_time_of_day(raw: str) -> time:
    """Parse ``10:00`` (or ``10:00:30``, or ``10h00``) into a ``time``."""
    text = raw.strip().replace("h", ":").replace(".", ":")
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    raise ValidationError(f"`{raw}` isn't a valid time of day. Use 24-hour `HH:MM`, e.g. `10:00`.")


def parse_duration_minutes(value: int) -> int:
    """Validate a class length in minutes."""
    if value <= 0:
        raise ValidationError("Duration must be at least 1 minute.")
    if value > MAX_DURATION_MINUTES:
        hours = MAX_DURATION_MINUTES // 60
        raise ValidationError(
            f"Duration must be {MAX_DURATION_MINUTES} minutes or less ({hours}h)."
        )
    return value
