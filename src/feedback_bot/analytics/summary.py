"""Session/cohort summary assembly and presentation helpers.

Pure functions only -- these take plain rows (already loaded by the caller) and
return plain data or display strings.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from feedback_bot.analytics.nps import (
    MAX_RATING,
    MIN_RATING,
    NpsResult,
    compute_nps,
    rating_distribution,
)

DEFAULT_MIN_AGGREGATE_COUNT = 3
RECENT_COMMENT_LIMIT = 5


@dataclass(frozen=True, slots=True)
class CommentEntry:
    """A single free-text comment, already stripped of identity when anonymous."""

    comment: str
    submitted_at: datetime
    rating: int
    display_name: str | None = None


@dataclass(frozen=True, slots=True)
class SessionSummary:
    """Everything a mentor sees about one scope (session, cohort, module...)."""

    label: str
    anonymous: bool
    enrolled: int
    nps: NpsResult
    distribution: Mapping[int, int]
    recent_comments: tuple[CommentEntry, ...]
    min_aggregate_count: int = DEFAULT_MIN_AGGREGATE_COUNT

    @property
    def responses(self) -> int:
        return self.nps.responses

    @property
    def response_rate(self) -> float | None:
        """Responses divided by enrolled students, as a percentage."""
        if self.enrolled <= 0:
            return None
        value = Decimal(self.responses) * 100 / Decimal(self.enrolled)
        return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def build_summary(
    *,
    label: str,
    ratings: Iterable[int],
    comments: Sequence[CommentEntry] = (),
    enrolled: int = 0,
    anonymous: bool = False,
    min_aggregate_count: int = DEFAULT_MIN_AGGREGATE_COUNT,
    comment_limit: int = RECENT_COMMENT_LIMIT,
) -> SessionSummary:
    """Assemble a summary from raw ratings and comments.

    In anonymous mode every comment's ``display_name`` is dropped here, so a
    caller cannot accidentally render a name it should not have.
    """
    materialised = list(ratings)
    recent = sorted(comments, key=lambda entry: entry.submitted_at, reverse=True)[:comment_limit]
    if anonymous:
        recent = [
            CommentEntry(
                comment=entry.comment,
                submitted_at=entry.submitted_at,
                rating=entry.rating,
                display_name=None,
            )
            for entry in recent
        ]
    return SessionSummary(
        label=label,
        anonymous=anonymous,
        enrolled=enrolled,
        nps=compute_nps(materialised),
        distribution=rating_distribution(materialised),
        recent_comments=tuple(recent),
        min_aggregate_count=min_aggregate_count,
    )


def format_count(
    count: int, *, anonymous: bool, threshold: int = DEFAULT_MIN_AGGREGATE_COUNT
) -> str:
    """Render a bucket count, masking small non-zero counts in anonymous mode.

    A count of 1 or 2 in an anonymous session can identify the respondent when
    combined with who was in the room, so it is shown as "<3". Zero is safe and
    is shown as-is.
    """
    if anonymous and 0 < count < threshold:
        return f"<{threshold}"
    return str(count)


def format_nps(score: float | None) -> str:
    """Render an NPS score with an explicit sign, or "n/a" when undefined."""
    if score is None:
        return "n/a"
    return f"{score:+.1f}"


def format_rate(rate: float | None) -> str:
    """Render a percentage to one decimal, or "n/a" when undefined."""
    if rate is None:
        return "n/a"
    return f"{rate:.1f}%"


def render_distribution(summary: SessionSummary, *, width: int = 12) -> str:
    """Render the 0-10 rating histogram as a fixed-width text block."""
    peak = max(summary.distribution.values(), default=0)
    lines: list[str] = []
    for rating in range(MIN_RATING, MAX_RATING + 1):
        count = summary.distribution[rating]
        filled = 0 if peak == 0 else round(count / peak * width)
        bar = "█" * filled if filled else ""
        label = format_count(
            count, anonymous=summary.anonymous, threshold=summary.min_aggregate_count
        )
        lines.append(f"{rating:>2} │{bar:<{width}}│ {label}")
    return "\n".join(lines)
