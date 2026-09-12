"""Feedback submission rules, independent of Discord.

The Discord layer collects text; this module decides whether that text becomes
a row. Keeping it here means the modal and the tests exercise identical logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import Session, SessionStatus
from feedback_bot.hashing import student_hash
from feedback_bot.timeutils import ensure_aware_optional, now_utc
from feedback_bot.validation import ValidationError, clean_comment, parse_rating


class FeedbackError(RuntimeError):
    """Base class for submission failures; ``message`` is user-facing."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AlreadySubmittedError(FeedbackError):
    def __init__(self) -> None:
        super().__init__("You've already submitted feedback for this session.")


class SessionNotOpenError(FeedbackError):
    def __init__(self, status: SessionStatus) -> None:
        if status is SessionStatus.CLOSED:
            message = "Feedback for this session is closed. Thanks anyway!"
        else:
            message = "Feedback for this session isn't open yet."
        super().__init__(message)
        self.status = status


class NotEnrolledError(FeedbackError):
    def __init__(self) -> None:
        super().__init__(
            "You aren't on the active roll for this session's cohort, so your "
            "feedback can't be recorded. Please contact an admin."
        )


@dataclass(frozen=True, slots=True)
class SubmissionResult:
    """What was stored, for logging and the thank-you message."""

    response_id: int
    session_id: int
    rating: int
    anonymous: bool
    has_comment: bool


async def submit_feedback(
    session: AsyncSession,
    *,
    training: Session,
    discord_user_id: int,
    raw_rating: str,
    raw_comment: str | None,
    secret: str,
    now: datetime | None = None,
) -> SubmissionResult:
    """Validate and persist one student's feedback.

    Raises:
        ValidationError: the rating or comment is unacceptable.
        SessionNotOpenError: the window is not open (or has already closed).
        NotEnrolledError: the submitter is not an active student of the cohort.
        AlreadySubmittedError: this student already answered for this session.
    """
    rating = parse_rating(raw_rating)
    comment = clean_comment(raw_comment)
    moment = now or now_utc()

    if training.status is not SessionStatus.OPEN:
        raise SessionNotOpenError(training.status)
    closes_at = ensure_aware_optional(training.closes_at)
    if closes_at is not None and moment > closes_at:
        raise SessionNotOpenError(SessionStatus.CLOSED)

    student = await repo.get_student(
        session, discord_user_id=discord_user_id, cohort_id=training.cohort_id
    )
    if student is None:
        raise NotEnrolledError

    digest = student_hash(training.id, discord_user_id, secret)

    try:
        response = await repo.insert_response(
            session,
            session_id=training.id,
            # Anonymous sessions must not retain the link to the student row.
            student_id=None if training.anonymous else student.id,
            student_hash=digest,
            rating=rating,
            comment=comment,
        )
    except repo.DuplicateFeedbackError as exc:
        raise AlreadySubmittedError from exc

    return SubmissionResult(
        response_id=response.id,
        session_id=training.id,
        rating=rating,
        anonymous=training.anonymous,
        has_comment=comment is not None,
    )


__all__ = [
    "AlreadySubmittedError",
    "FeedbackError",
    "NotEnrolledError",
    "SessionNotOpenError",
    "SubmissionResult",
    "ValidationError",
    "submit_feedback",
]
