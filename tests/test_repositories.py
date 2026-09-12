"""Query layer: scopes, denominators, privacy and roster behaviour."""

from __future__ import annotations

from datetime import timedelta

import pytest
from tests.conftest import SECRET, WINDOW_HOURS

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.hashing import student_hash


async def add_response(db, session_id, user_id, rating, comment=None, student_id=None):
    return await repo.insert_response(
        db,
        session_id=session_id,
        student_id=student_id,
        student_hash=student_hash(session_id, user_id, SECRET),
        rating=rating,
        comment=comment,
    )


async def test_cohort_names_are_unique(database, seeded, now):
    async with database.session() as db:
        with pytest.raises(repo.DuplicateRecordError, match="already exists"):
            await repo.create_cohort(db, name="Cohort 7", start_date=now.date())


async def test_module_names_are_unique_within_a_cohort(database, seeded):
    async with database.session() as db:
        with pytest.raises(repo.DuplicateRecordError):
            await repo.create_module(db, name="Async Python", cohort_id=seeded.cohort_id)


async def test_a_mentor_is_registered_once(database, seeded):
    async with database.session() as db:
        with pytest.raises(repo.DuplicateRecordError, match="already registered"):
            await repo.create_mentor(db, discord_user_id=900, display_name="Duplicate")


async def test_enrolling_into_a_new_cohort_deactivates_the_old_one(database, seeded, now):
    async with database.session() as db:
        other = await repo.create_cohort(db, name="Cohort 8", start_date=now.date())
        await repo.enrol_student(
            db, discord_user_id=101, cohort_id=other.id, display_name="Student 1"
        )
        assert await repo.count_active_students(db, cohort_id=seeded.cohort_id) == 2
        assert await repo.count_active_students(db, cohort_id=other.id) == 1


async def test_unenrol_deactivates_and_is_idempotent(database, seeded):
    async with database.session() as db:
        assert await repo.unenrol_student(db, discord_user_id=101) == 1
        assert await repo.unenrol_student(db, discord_user_id=101) == 0
        assert await repo.count_active_students(db, cohort_id=seeded.cohort_id) == 2


async def test_find_session_by_id_or_title(database, seeded):
    async with database.session() as db:
        by_id = await repo.find_session(db, str(seeded.session_id))
        by_title = await repo.find_session(db, "intro to ASYNCIO")
        assert by_id is not None
        assert by_title is not None
        assert by_id.id == by_title.id == seeded.session_id


async def test_due_scheduled_sessions_only_returns_past_end_times(database, seeded, now):
    async with database.session() as db:
        due = await repo.due_scheduled_sessions(db, now=now)
        assert [training.id for training in due] == [seeded.session_id]
        earlier = await repo.due_scheduled_sessions(db, now=now - timedelta(hours=1))
        assert earlier == []


async def test_expired_open_sessions_respects_the_window(database, open_session, now):
    async with database.session() as db:
        assert await repo.expired_open_sessions(db, now=now) == []
        expired = await repo.expired_open_sessions(
            db, now=now + timedelta(hours=WINDOW_HOURS, seconds=1)
        )
        assert [training.id for training in expired] == [open_session.session_id]


async def test_latest_session_for_mentor_prefers_the_most_recent(database, seeded, now):
    async with database.session() as db:
        newer = await repo.create_session(
            db,
            title="Later session",
            module_id=seeded.module_id,
            mentor_id=seeded.mentor_id,
            cohort_id=seeded.cohort_id,
            scheduled_end=now + timedelta(days=1),
        )
        found = await repo.latest_session_for_mentor(
            db, mentor_id=seeded.mentor_id, statuses=(SessionStatus.SCHEDULED,)
        )
        assert found is not None
        assert found.id == newer.id


async def test_scope_session_collects_only_its_own_ratings(database, open_session, now):
    async with database.session() as db:
        other = await repo.create_session(
            db,
            title="Other session",
            module_id=open_session.module_id,
            mentor_id=open_session.mentor_id,
            cohort_id=open_session.cohort_id,
            scheduled_end=now,
        )
        await add_response(db, open_session.session_id, 101, 10)
        await add_response(db, open_session.session_id, 102, 8)
        await add_response(db, other.id, 101, 0)

        training = await repo.get_session(db, open_session.session_id)
        ratings = await repo.ratings_in_scope(db, repo.scope_session(training))
        assert sorted(ratings) == [8, 10]


async def test_cohort_scope_spans_every_session(database, open_session, now):
    async with database.session() as db:
        other = await repo.create_session(
            db,
            title="Other session",
            module_id=open_session.module_id,
            mentor_id=open_session.mentor_id,
            cohort_id=open_session.cohort_id,
            scheduled_end=now,
        )
        await add_response(db, open_session.session_id, 101, 10)
        await add_response(db, other.id, 101, 0)

        cohort = await repo.find_cohort(db, str(open_session.cohort_id))
        scope = repo.scope_cohort(cohort)
        assert sorted(await repo.ratings_in_scope(db, scope)) == [0, 10]
        assert await repo.count_sessions_in_scope(db, scope) == 2
        # Three active students across two sessions.
        assert await repo.expected_responses_in_scope(db, scope) == 6


async def test_expected_responses_tracks_active_enrolment(database, open_session):
    async with database.session() as db:
        training = await repo.get_session(db, open_session.session_id)
        scope = repo.scope_session(training)
        assert await repo.expected_responses_in_scope(db, scope) == 3
        await repo.unenrol_student(db, discord_user_id=101)
        assert await repo.expected_responses_in_scope(db, scope) == 2


async def test_range_scope_filters_on_scheduled_end(database, open_session, now):
    async with database.session() as db:
        await add_response(db, open_session.session_id, 101, 9)
        training = await repo.get_session(db, open_session.session_id)
        inside = repo.scope_range(now - timedelta(days=1), now + timedelta(days=1))
        outside = repo.scope_range(now + timedelta(days=1), now + timedelta(days=2))
        assert await repo.ratings_in_scope(db, inside) == [9]
        assert await repo.ratings_in_scope(db, outside) == []
        assert training.scheduled_end is not None


async def test_recent_responses_show_names_when_identified(database, open_session):
    async with database.session() as db:
        student = await repo.get_student(db, discord_user_id=101, cohort_id=open_session.cohort_id)
        await add_response(db, open_session.session_id, 101, 9, "nice", student_id=student.id)
        training = await repo.get_session(db, open_session.session_id)
        rows = await repo.recent_responses(db, repo.scope_session(training))
        assert rows[0].display_name == "Student 1"
        assert rows[0].comment == "nice"


async def test_recent_responses_never_name_anonymous_submitters(database, open_session):
    async with database.session() as db:
        training = await repo.get_session(db, open_session.session_id)
        training.anonymous = True
        student = await repo.get_student(db, discord_user_id=101, cohort_id=open_session.cohort_id)
        # Even if a student id were attached, the session's flag wins.
        await add_response(db, open_session.session_id, 101, 9, "candid", student_id=student.id)
        rows = await repo.recent_responses(db, repo.scope_session(training))
        assert rows[0].display_name is None
        assert rows[0].anonymous is True
        assert rows[0].comment == "candid"


async def test_comments_in_scope_returns_only_commented_responses(database, open_session):
    async with database.session() as db:
        await add_response(db, open_session.session_id, 101, 9, "with comment")
        await add_response(db, open_session.session_id, 102, 8, None)
        training = await repo.get_session(db, open_session.session_id)
        comments = await repo.comments_in_scope(db, repo.scope_session(training))
        assert [entry.comment for entry in comments] == ["with comment"]


async def test_export_rows_drop_identity_for_anonymous_sessions(database, open_session, now):
    async with database.session() as db:
        student = await repo.get_student(db, discord_user_id=101, cohort_id=open_session.cohort_id)
        await add_response(db, open_session.session_id, 101, 9, "named", student_id=student.id)

        anon = await repo.create_session(
            db,
            title="Anon session",
            module_id=open_session.module_id,
            mentor_id=open_session.mentor_id,
            cohort_id=open_session.cohort_id,
            scheduled_end=now,
            anonymous=True,
        )
        await add_response(db, anon.id, 102, 10, "secret")

        rows = await repo.export_rows_for_cohort(db, cohort_id=open_session.cohort_id)
        by_title = {row.session_title: row for row in rows}
        assert by_title["Intro to asyncio"].student_display_name == "Student 1"
        assert by_title["Anon session"].student_display_name is None
        assert by_title["Anon session"].student_discord_id is None
        assert by_title["Anon session"].anonymous is True
