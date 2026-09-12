"""Submission rules: duplicates, windows, enrolment and anonymity.

These run against a real schema, so the duplicate check exercises the
``(session_id, student_hash)`` unique constraint rather than a Python guard.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from tests.conftest import OUTSIDER_ID, SECRET, WINDOW_HOURS

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import FeedbackResponse, SessionStatus
from feedback_bot.hashing import student_hash
from feedback_bot.services.feedback_service import (
    AlreadySubmittedError,
    NotEnrolledError,
    SessionNotOpenError,
    submit_feedback,
)
from feedback_bot.validation import ValidationError


async def submit(database, session_id, user_id, rating="9", comment=None, now=None):
    async with database.session() as db:
        training = await repo.get_session(db, session_id)
        return await submit_feedback(
            db,
            training=training,
            discord_user_id=user_id,
            raw_rating=rating,
            raw_comment=comment,
            secret=SECRET,
            now=now,
        )


async def responses(database, session_id):
    async with database.session() as db:
        rows = await db.scalars(
            select(FeedbackResponse).where(FeedbackResponse.session_id == session_id)
        )
        return list(rows.all())


async def test_feedback_is_persisted(database, open_session, now):
    result = await submit(
        database, open_session.session_id, open_session.student_discord_ids[0], "9", "Great", now
    )
    assert result.rating == 9
    stored = await responses(database, open_session.session_id)
    assert len(stored) == 1
    assert stored[0].rating == 9
    assert stored[0].comment == "Great"
    assert stored[0].student_id is not None


async def test_hash_is_stored_for_every_response(database, open_session, now):
    user_id = open_session.student_discord_ids[0]
    await submit(database, open_session.session_id, user_id, "8", None, now)
    stored = (await responses(database, open_session.session_id))[0]
    assert stored.student_hash == student_hash(open_session.session_id, user_id, SECRET)


async def test_second_submission_by_same_student_is_rejected(database, open_session, now):
    user_id = open_session.student_discord_ids[0]
    await submit(database, open_session.session_id, user_id, "9", "first", now)
    with pytest.raises(AlreadySubmittedError) as excinfo:
        await submit(database, open_session.session_id, user_id, "1", "second", now)
    assert "already submitted" in excinfo.value.message.lower()
    stored = await responses(database, open_session.session_id)
    assert len(stored) == 1
    assert stored[0].comment == "first"


async def test_different_students_can_each_submit(database, open_session, now):
    for index, user_id in enumerate(open_session.student_discord_ids):
        await submit(database, open_session.session_id, user_id, str(index + 8), None, now)
    assert len(await responses(database, open_session.session_id)) == 3


async def test_duplicate_is_rejected_at_the_database_level(database, open_session):
    """Two identical inserts fail even when the service layer is bypassed."""
    digest = student_hash(open_session.session_id, 101, SECRET)
    async with database.session() as db:
        await repo.insert_response(
            db,
            session_id=open_session.session_id,
            student_id=None,
            student_hash=digest,
            rating=9,
            comment=None,
        )
    with pytest.raises(repo.DuplicateFeedbackError):
        async with database.session() as db:
            await repo.insert_response(
                db,
                session_id=open_session.session_id,
                student_id=None,
                student_hash=digest,
                rating=1,
                comment=None,
            )
    assert len(await responses(database, open_session.session_id)) == 1


async def test_anonymous_session_stores_no_student_link(database, open_session, now):
    async with database.session() as db:
        training = await repo.get_session(db, open_session.session_id)
        training.anonymous = True

    user_id = open_session.student_discord_ids[0]
    result = await submit(database, open_session.session_id, user_id, "10", "anon note", now)
    assert result.anonymous is True

    stored = (await responses(database, open_session.session_id))[0]
    assert stored.student_id is None
    assert stored.student_hash == student_hash(open_session.session_id, user_id, SECRET)


async def test_anonymous_duplicates_are_still_caught_by_the_hash(database, open_session, now):
    async with database.session() as db:
        training = await repo.get_session(db, open_session.session_id)
        training.anonymous = True
    user_id = open_session.student_discord_ids[0]
    await submit(database, open_session.session_id, user_id, "10", None, now)
    with pytest.raises(AlreadySubmittedError):
        await submit(database, open_session.session_id, user_id, "0", None, now)


async def test_scheduled_session_is_not_open_yet(database, seeded, now):
    with pytest.raises(SessionNotOpenError) as excinfo:
        await submit(database, seeded.session_id, seeded.student_discord_ids[0], "9", None, now)
    assert "isn't open yet" in excinfo.value.message


async def test_closed_session_rejects_submissions(database, open_session, now):
    async with database.session() as db:
        training = await repo.get_session(db, open_session.session_id)
        repo.mark_closed(training, now=now)
        assert training.status is SessionStatus.CLOSED
    with pytest.raises(SessionNotOpenError):
        await submit(database, open_session.session_id, open_session.student_discord_ids[0], "9")


async def test_submission_after_the_window_is_rejected(database, open_session, now):
    too_late = now + timedelta(hours=WINDOW_HOURS, minutes=1)
    with pytest.raises(SessionNotOpenError):
        await submit(
            database,
            open_session.session_id,
            open_session.student_discord_ids[0],
            "9",
            None,
            too_late,
        )


async def test_non_enrolled_user_cannot_submit(database, open_session, now):
    with pytest.raises(NotEnrolledError):
        await submit(database, open_session.session_id, OUTSIDER_ID, "9", None, now)


async def test_unenrolled_student_cannot_submit(database, open_session, now):
    user_id = open_session.student_discord_ids[0]
    async with database.session() as db:
        await repo.unenrol_student(db, discord_user_id=user_id)
    with pytest.raises(NotEnrolledError):
        await submit(database, open_session.session_id, user_id, "9", None, now)


@pytest.mark.parametrize("rating", ["11", "-1", "abc", "", "7.5"])
async def test_invalid_ratings_are_rejected_and_store_nothing(database, open_session, now, rating):
    with pytest.raises(ValidationError):
        await submit(
            database,
            open_session.session_id,
            open_session.student_discord_ids[0],
            rating,
            None,
            now,
        )
    assert await responses(database, open_session.session_id) == []


async def test_overlong_comment_is_rejected(database, open_session, now):
    with pytest.raises(ValidationError, match="maximum is 1000"):
        await submit(
            database,
            open_session.session_id,
            open_session.student_discord_ids[0],
            "9",
            "x" * 1001,
            now,
        )
