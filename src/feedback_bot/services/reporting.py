"""Bridges the database to the pure analytics layer.

Aggregates are always computed here, on demand, from rows -- nothing is cached.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from feedback_bot.analytics.summary import (
    DEFAULT_MIN_AGGREGATE_COUNT,
    RECENT_COMMENT_LIMIT,
    SessionSummary,
    build_summary,
)
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import Session


async def summarise_scope(
    session: AsyncSession,
    scope: repo.Scope,
    *,
    min_aggregate_count: int = DEFAULT_MIN_AGGREGATE_COUNT,
    comment_limit: int = RECENT_COMMENT_LIMIT,
) -> SessionSummary:
    """Build a summary for any scope (session, cohort, module, mentor, range)."""
    ratings = await repo.ratings_in_scope(session, scope)
    comments = await repo.comments_in_scope(session, scope, limit=comment_limit)
    enrolled = await repo.expected_responses_in_scope(session, scope)
    return build_summary(
        label=scope.label,
        ratings=ratings,
        comments=comments,
        enrolled=enrolled,
        anonymous=scope.anonymous,
        min_aggregate_count=min_aggregate_count,
        comment_limit=comment_limit,
    )


async def summarise_session(
    session: AsyncSession,
    training: Session,
    *,
    min_aggregate_count: int = DEFAULT_MIN_AGGREGATE_COUNT,
    comment_limit: int = RECENT_COMMENT_LIMIT,
) -> SessionSummary:
    """Summary for a single session, including its anonymity setting."""
    return await summarise_scope(
        session,
        repo.scope_session(training),
        min_aggregate_count=min_aggregate_count,
        comment_limit=comment_limit,
    )
