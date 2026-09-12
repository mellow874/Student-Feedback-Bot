"""Pure analytics layer.

Nothing in this package may import ``discord``, ``sqlalchemy`` or any other
I/O library: every function here takes plain data and returns plain data so the
NPS and summary rules can be unit-tested without a bot or a database.
"""

from feedback_bot.analytics.nps import (
    DETRACTOR_MAX,
    PROMOTER_MIN,
    Bucket,
    NpsResult,
    classify,
    compute_nps,
    rating_distribution,
)
from feedback_bot.analytics.summary import (
    CommentEntry,
    SessionSummary,
    build_summary,
    format_count,
    format_nps,
    format_rate,
)

__all__ = [
    "DETRACTOR_MAX",
    "PROMOTER_MIN",
    "Bucket",
    "CommentEntry",
    "NpsResult",
    "SessionSummary",
    "build_summary",
    "classify",
    "compute_nps",
    "format_count",
    "format_nps",
    "format_rate",
    "rating_distribution",
]
