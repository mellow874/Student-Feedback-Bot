"""Melsoft's real shape: several courses, many cohorts, concurrent classes.

Cohorts are named the way the academy names its channels (`2026-cs-jan`), so a
course is a naming convention over cohorts rather than an entity of its own.
These tests prove the parts that matter at that scale: simultaneous classes all
open, every student is prompted about their own cohort and no one else's, and
analytics stay isolated per cohort, module and mentor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from tests.conftest import FakeUser

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.scheduler.jobs import FeedbackScheduler
from feedback_bot.services.reporting import summarise_scope

MONDAY_10AM = datetime(2026, 9, 14, 8, 0, tzinfo=UTC)  # 10:00 SAST
HOUR = timedelta(hours=1)

# course slug -> (mentor display names, cohort intakes)
ACADEMY = {
    "cs": (("CS Mentor A", "CS Mentor B"), ("jan", "apr", "jun")),
    "sd": (("SD Mentor A", "SD Mentor B"), ("jan", "jun")),
    "ds": (("DS Mentor A",), ("jun",)),
    "aise": (("AI Mentor A",), ("apr",)),
}
# Each intake attends at a different hour; courses overlap with each other.
INTAKE_HOUR = {"jan": 0, "apr": 1, "jun": 2}
STUDENTS_PER_COHORT = 3


@dataclass
class World:
    """Ids for the whole academy, keyed by `<course>-<intake>`."""

    cohorts: dict[str, int] = field(default_factory=dict)
    modules: dict[str, int] = field(default_factory=dict)
    mentors: dict[str, int] = field(default_factory=dict)
    sessions: dict[str, int] = field(default_factory=dict)
    students: dict[str, list[int]] = field(default_factory=dict)

    @property
    def all_student_ids(self) -> list[int]:
        return [user_id for ids in self.students.values() for user_id in ids]


async def build_academy(database, *, monday: datetime = MONDAY_10AM) -> World:
    """Create 4 courses, 7 cohorts, 6 mentors, 21 students and this week's classes."""
    world = World()
    next_student_id = 2000

    async with database.session() as db:
        for course, (mentor_names, intakes) in ACADEMY.items():
            mentor_ids = []
            for name in mentor_names:
                mentor = await repo.create_mentor(
                    db, discord_user_id=1000 + len(world.mentors), display_name=name
                )
                world.mentors[name] = mentor.id
                mentor_ids.append(mentor.id)

            for index, intake in enumerate(intakes):
                key = f"{course}-{intake}"
                cohort = await repo.create_cohort(
                    db, name=f"2026-{course}-{intake}", start_date=monday.date()
                )
                world.cohorts[key] = cohort.id

                module = await repo.create_module(
                    db, name=f"{course.upper()} Week 1", cohort_id=cohort.id
                )
                world.modules[key] = module.id

                world.students[key] = []
                for _ in range(STUDENTS_PER_COHORT):
                    next_student_id += 1
                    await repo.enrol_student(
                        db,
                        discord_user_id=next_student_id,
                        cohort_id=cohort.id,
                        display_name=f"{key} student {next_student_id}",
                    )
                    world.students[key].append(next_student_id)

                # Mentors alternate across intakes; every class lasts an hour.
                training = await repo.create_session(
                    db,
                    title=f"{course.upper()} {intake} Monday class",
                    module_id=module.id,
                    mentor_id=mentor_ids[index % len(mentor_ids)],
                    cohort_id=cohort.id,
                    scheduled_end=monday + INTAKE_HOUR[intake] * HOUR + HOUR,
                )
                world.sessions[key] = training.id
    return world


@pytest.fixture
async def academy(database, fake_bot):
    world = await build_academy(database)
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in world.all_student_ids}
    return world


def keys_at(hour_offset: int) -> list[str]:
    """Cohort keys whose class ends at a given hour offset from 10:00."""
    return [
        f"{course}-{intake}"
        for course, (_, intakes) in ACADEMY.items()
        for intake in intakes
        if INTAKE_HOUR[intake] == hour_offset
    ]


async def test_the_academy_builds_as_expected(academy):
    assert len(academy.cohorts) == 7
    assert len(academy.mentors) == 6
    assert len(academy.all_student_ids) == 21
    # Three courses run a "jan" intake... only cs and sd do; check the overlap.
    assert set(keys_at(0)) == {"cs-jan", "sd-jan"}
    assert set(keys_at(1)) == {"cs-apr", "aise-apr"}
    assert set(keys_at(2)) == {"cs-jun", "sd-jun", "ds-jun"}


async def test_classes_ending_together_all_open_in_one_sweep(database, fake_bot, academy):
    """The 12:00 slot: three courses finish at the same instant."""
    scheduler = FeedbackScheduler(fake_bot)
    noon_keys = keys_at(2)

    opened = await scheduler.open_due_sessions(MONDAY_10AM + 3 * HOUR)
    # Every class up to and including the 12:00 slot is now due.
    assert opened == len(academy.sessions)

    async with database.session() as db:
        for key in noon_keys:
            training = await repo.get_session(db, academy.sessions[key])
            assert training.status is SessionStatus.OPEN, key


async def test_only_the_earlier_slots_open_before_the_later_class_ends(database, fake_bot, academy):
    """A 10:00 class closing at 11:00 must not open the 12:00 cohorts early."""
    scheduler = FeedbackScheduler(fake_bot)

    opened = await scheduler.open_due_sessions(MONDAY_10AM + HOUR + timedelta(minutes=1))
    assert opened == len(keys_at(0))

    async with database.session() as db:
        for key in keys_at(0):
            assert (await repo.get_session(db, academy.sessions[key])).status is SessionStatus.OPEN
        for key in keys_at(1) + keys_at(2):
            assert (
                await repo.get_session(db, academy.sessions[key])
            ).status is SessionStatus.SCHEDULED, key


async def test_every_student_is_prompted_about_their_own_cohort_only(database, fake_bot, academy):
    """The isolation guarantee: 21 students, 21 DMs, zero cross-talk."""
    scheduler = FeedbackScheduler(fake_bot)
    await scheduler.open_due_sessions(MONDAY_10AM + 3 * HOUR)

    for key, student_ids in academy.students.items():
        expected = f"feedback:session:{academy.sessions[key]}"
        for user_id in student_ids:
            messages = fake_bot.users[user_id].messages
            assert len(messages) == 1, f"{key} student {user_id} got {len(messages)} DMs"
            buttons = [item.custom_id for item in messages[0]["view"].children]
            assert buttons == [expected], f"{key} student {user_id} got the wrong session"

    total_dms = sum(len(user.messages) for user in fake_bot.users.values())
    assert total_dms == len(academy.all_student_ids) == 21


async def submit(database, session_id: int, user_id: int, rating: int) -> None:
    async with database.session() as db:
        await repo.insert_response(
            db,
            session_id=session_id,
            student_id=None,
            student_hash=f"hash-{session_id}-{user_id}",
            rating=rating,
            comment=None,
        )


async def test_analytics_stay_isolated_per_cohort(database, fake_bot, academy):
    """Each cohort's NPS reflects only its own students."""
    scheduler = FeedbackScheduler(fake_bot)
    await scheduler.open_due_sessions(MONDAY_10AM + 3 * HOUR)

    # cs-jan loves it, cs-jun does not, sd-jan is lukewarm.
    for user_id in academy.students["cs-jan"]:
        await submit(database, academy.sessions["cs-jan"], user_id, 10)
    for user_id in academy.students["cs-jun"]:
        await submit(database, academy.sessions["cs-jun"], user_id, 3)
    for user_id in academy.students["sd-jan"]:
        await submit(database, academy.sessions["sd-jan"], user_id, 8)

    async with database.session() as db:
        scores = {}
        for key in ("cs-jan", "cs-jun", "sd-jan", "aise-apr"):
            cohort = await repo.find_cohort(db, str(academy.cohorts[key]))
            summary = await summarise_scope(db, repo.scope_cohort(cohort))
            scores[key] = (summary.nps.score, summary.responses, summary.enrolled)

    assert scores["cs-jan"] == (100.0, 3, 3)
    assert scores["cs-jun"] == (-100.0, 3, 3)
    assert scores["sd-jan"] == (0.0, 3, 3)
    # A cohort nobody answered for reports "no data", not a misleading zero.
    assert scores["aise-apr"] == (None, 0, 3)


async def test_mentor_scope_covers_only_their_own_classes(database, fake_bot, academy):
    scheduler = FeedbackScheduler(fake_bot)
    await scheduler.open_due_sessions(MONDAY_10AM + 3 * HOUR)

    # CS Mentor A takes the jan and jun intakes; CS Mentor B takes apr.
    for user_id in academy.students["cs-jan"]:
        await submit(database, academy.sessions["cs-jan"], user_id, 10)
    for user_id in academy.students["cs-apr"]:
        await submit(database, academy.sessions["cs-apr"], user_id, 0)

    async with database.session() as db:
        mentor_a = await repo.find_mentor(db, "CS Mentor A")
        mentor_b = await repo.find_mentor(db, "CS Mentor B")
        a = await summarise_scope(db, repo.scope_mentor(mentor_a))
        b = await summarise_scope(db, repo.scope_mentor(mentor_b))

    assert a.nps.score == 100.0
    assert b.nps.score == -100.0
    assert a.responses == b.responses == 3


async def test_each_mentor_default_resolves_to_their_own_latest_session(database, academy):
    """Six mentors running `/session end` at once must not collide."""
    async with database.session() as db:
        for name, mentor_id in academy.mentors.items():
            latest = await repo.latest_session_for_mentor(
                db,
                mentor_id=mentor_id,
                statuses=(SessionStatus.OPEN, SessionStatus.SCHEDULED),
            )
            assert latest is not None, name
            assert latest.mentor_id == mentor_id, name


async def test_course_level_nps_needs_rolling_up_its_cohorts(database, fake_bot, academy):
    """Known limitation: a course is a naming convention, not an entity.

    "How is Cybersecurity doing?" means summing its cohorts by hand; there is no
    single scope for it. This test documents that shape so a future Course
    entity has something to replace.
    """
    scheduler = FeedbackScheduler(fake_bot)
    await scheduler.open_due_sessions(MONDAY_10AM + 3 * HOUR)

    for key, rating in (("cs-jan", 10), ("cs-apr", 9), ("cs-jun", 0)):
        for user_id in academy.students[key]:
            await submit(database, academy.sessions[key], user_id, rating)

    cs_keys = [key for key in academy.cohorts if key.startswith("cs-")]
    assert len(cs_keys) == 3

    async with database.session() as db:
        per_cohort = []
        for key in cs_keys:
            cohort = await repo.find_cohort(db, str(academy.cohorts[key]))
            per_cohort.append(await summarise_scope(db, repo.scope_cohort(cohort)))

    # Three separate queries, three separate numbers...
    assert [summary.nps.score for summary in per_cohort] == [100.0, 100.0, -100.0]
    # ...and no single command that returns the course's true blended NPS,
    # which over 9 responses (6 promoters, 3 detractors) would be +33.3.
    promoters = sum(summary.nps.promoters for summary in per_cohort)
    detractors = sum(summary.nps.detractors for summary in per_cohort)
    responses = sum(summary.responses for summary in per_cohort)
    assert (promoters, detractors, responses) == (6, 3, 9)
    assert round((promoters - detractors) / responses * 100, 1) == 33.3
