"""Query layer.

Every function takes an :class:`AsyncSession` and returns ORM objects or plain
data. Nothing here knows about Discord.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, Select, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from feedback_bot.analytics.summary import CommentEntry
from feedback_bot.db.models import (
    Cohort,
    FeedbackResponse,
    Mentor,
    Module,
    RecurringClass,
    Session,
    SessionStatus,
    Student,
)
from feedback_bot.exporting import ExportRow
from feedback_bot.timeutils import ensure_aware

AUTOCOMPLETE_LIMIT = 25


class DuplicateFeedbackError(RuntimeError):
    """Raised when a student submits twice for the same session."""


class DuplicateRecordError(RuntimeError):
    """Raised when a uniquely-named record already exists."""


# --------------------------------------------------------------------------- #
# Cohorts
# --------------------------------------------------------------------------- #
async def create_cohort(
    session: AsyncSession, *, name: str, start_date: date, end_date: date | None = None
) -> Cohort:
    cohort = Cohort(name=name, start_date=start_date, end_date=end_date)
    session.add(cohort)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise DuplicateRecordError(f"A cohort named {name!r} already exists.") from exc
    return cohort


async def list_cohorts(session: AsyncSession) -> Sequence[Cohort]:
    result = await session.scalars(select(Cohort).order_by(Cohort.start_date.desc(), Cohort.name))
    return result.all()


async def find_cohort(session: AsyncSession, reference: str) -> Cohort | None:
    """Resolve a cohort by numeric id (as sent by autocomplete) or by name."""
    if reference.isdigit():
        found = await session.get(Cohort, int(reference))
        if found is not None:
            return found
    match: Cohort | None = await session.scalar(
        select(Cohort).where(func.lower(Cohort.name) == reference.lower())
    )
    return match


async def search_cohorts(session: AsyncSession, term: str) -> Sequence[Cohort]:
    stmt = select(Cohort).order_by(Cohort.start_date.desc()).limit(AUTOCOMPLETE_LIMIT)
    if term:
        stmt = stmt.where(Cohort.name.ilike(f"%{term}%"))
    return (await session.scalars(stmt)).all()


# --------------------------------------------------------------------------- #
# Modules
# --------------------------------------------------------------------------- #
async def create_module(session: AsyncSession, *, name: str, cohort_id: int) -> Module:
    module = Module(name=name, cohort_id=cohort_id)
    session.add(module)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise DuplicateRecordError(
            f"A module named {name!r} already exists in that cohort."
        ) from exc
    return module


async def list_modules(session: AsyncSession, *, cohort_id: int | None = None) -> Sequence[Module]:
    stmt = (
        select(Module).options(selectinload(Module.cohort)).order_by(Module.cohort_id, Module.name)
    )
    if cohort_id is not None:
        stmt = stmt.where(Module.cohort_id == cohort_id)
    return (await session.scalars(stmt)).all()


async def find_module(
    session: AsyncSession, reference: str, *, cohort_id: int | None = None
) -> Module | None:
    if reference.isdigit():
        found = await session.get(Module, int(reference))
        if found is not None and (cohort_id is None or found.cohort_id == cohort_id):
            return found
    stmt = select(Module).where(func.lower(Module.name) == reference.lower())
    if cohort_id is not None:
        stmt = stmt.where(Module.cohort_id == cohort_id)
    match: Module | None = await session.scalar(stmt.limit(1))
    return match


async def search_modules(
    session: AsyncSession, term: str, *, cohort_id: int | None = None
) -> Sequence[Module]:
    stmt = (
        select(Module)
        .options(selectinload(Module.cohort))
        .order_by(Module.name)
        .limit(AUTOCOMPLETE_LIMIT)
    )
    if term:
        stmt = stmt.where(Module.name.ilike(f"%{term}%"))
    if cohort_id is not None:
        stmt = stmt.where(Module.cohort_id == cohort_id)
    return (await session.scalars(stmt)).all()


# --------------------------------------------------------------------------- #
# Mentors
# --------------------------------------------------------------------------- #
async def create_mentor(
    session: AsyncSession, *, discord_user_id: int, display_name: str
) -> Mentor:
    mentor = Mentor(discord_user_id=discord_user_id, display_name=display_name)
    session.add(mentor)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise DuplicateRecordError("That user is already registered as a mentor.") from exc
    return mentor


async def list_mentors(session: AsyncSession) -> Sequence[Mentor]:
    return (await session.scalars(select(Mentor).order_by(Mentor.display_name))).all()


async def get_mentor_by_discord_id(session: AsyncSession, discord_user_id: int) -> Mentor | None:
    mentor: Mentor | None = await session.scalar(
        select(Mentor).where(Mentor.discord_user_id == discord_user_id)
    )
    return mentor


async def find_mentor(session: AsyncSession, reference: str) -> Mentor | None:
    """Resolve a mentor by row id, Discord user id, mention or display name."""
    cleaned = reference.strip().strip("<@!>")
    if cleaned.isdigit():
        numeric = int(cleaned)
        by_discord = await session.scalar(select(Mentor).where(Mentor.discord_user_id == numeric))
        if by_discord is not None:
            return by_discord
        by_id = await session.get(Mentor, numeric)
        if by_id is not None:
            return by_id
    by_name: Mentor | None = await session.scalar(
        select(Mentor).where(func.lower(Mentor.display_name) == reference.lower()).limit(1)
    )
    return by_name


async def search_mentors(session: AsyncSession, term: str) -> Sequence[Mentor]:
    stmt = select(Mentor).order_by(Mentor.display_name).limit(AUTOCOMPLETE_LIMIT)
    if term:
        stmt = stmt.where(Mentor.display_name.ilike(f"%{term}%"))
    return (await session.scalars(stmt)).all()


# --------------------------------------------------------------------------- #
# Students
# --------------------------------------------------------------------------- #
async def enrol_student(
    session: AsyncSession, *, discord_user_id: int, cohort_id: int, display_name: str | None
) -> Student:
    """Enrol (or re-activate) a student, deactivating any other enrolment.

    A student belongs to exactly one active cohort; moving them simply flips
    the old enrolment inactive so historic feedback stays attached to it.
    """
    await session.execute(
        update(Student)
        .where(Student.discord_user_id == discord_user_id, Student.cohort_id != cohort_id)
        .values(active=False)
    )
    existing = await session.scalar(
        select(Student).where(
            Student.discord_user_id == discord_user_id, Student.cohort_id == cohort_id
        )
    )
    if existing is not None:
        existing.active = True
        if display_name:
            existing.display_name = display_name
        await session.flush()
        return existing

    student = Student(
        discord_user_id=discord_user_id, cohort_id=cohort_id, display_name=display_name, active=True
    )
    session.add(student)
    await session.flush()
    return student


async def unenrol_student(session: AsyncSession, *, discord_user_id: int) -> int:
    """Deactivate every enrolment for a user. Returns how many were affected."""
    result = cast(
        "CursorResult[Any]",
        await session.execute(
            update(Student)
            .where(Student.discord_user_id == discord_user_id, Student.active.is_(True))
            .values(active=False)
        ),
    )
    return int(result.rowcount or 0)


async def list_active_students(session: AsyncSession, *, cohort_id: int) -> Sequence[Student]:
    stmt = (
        select(Student)
        .where(Student.cohort_id == cohort_id, Student.active.is_(True))
        .order_by(Student.display_name, Student.id)
    )
    return (await session.scalars(stmt)).all()


async def count_active_students(session: AsyncSession, *, cohort_id: int) -> int:
    stmt = (
        select(func.count())
        .select_from(Student)
        .where(Student.cohort_id == cohort_id, Student.active.is_(True))
    )
    return int(await session.scalar(stmt) or 0)


async def get_student(
    session: AsyncSession, *, discord_user_id: int, cohort_id: int
) -> Student | None:
    student: Student | None = await session.scalar(
        select(Student).where(
            Student.discord_user_id == discord_user_id,
            Student.cohort_id == cohort_id,
            Student.active.is_(True),
        )
    )
    return student


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #
async def create_session(
    session: AsyncSession,
    *,
    title: str,
    module_id: int,
    mentor_id: int,
    cohort_id: int,
    scheduled_end: datetime,
    anonymous: bool = False,
    recurring_class_id: int | None = None,
) -> Session:
    training = Session(
        title=title,
        module_id=module_id,
        mentor_id=mentor_id,
        cohort_id=cohort_id,
        scheduled_end=scheduled_end,
        anonymous=anonymous,
        recurring_class_id=recurring_class_id,
        status=SessionStatus.SCHEDULED,
    )
    session.add(training)
    try:
        await session.flush()
    except IntegrityError as exc:
        # (recurring_class_id, scheduled_end) is unique: this timeslot has
        # already been materialised by another sweep.
        await session.rollback()
        raise DuplicateRecordError("That class has already been scheduled.") from exc
    await session.refresh(training, ["module", "mentor", "cohort"])
    return training


async def get_session(session: AsyncSession, session_id: int) -> Session | None:
    return await session.get(Session, session_id)


async def find_session(
    session: AsyncSession, reference: str, *, mentor_id: int | None = None
) -> Session | None:
    """Resolve a session by id (autocomplete sends the id) or exact title."""
    if reference.isdigit():
        found = await session.get(Session, int(reference))
        if found is not None:
            return found
    stmt = (
        select(Session)
        .where(func.lower(Session.title) == reference.lower())
        .order_by(Session.scheduled_end.desc())
        .limit(1)
    )
    if mentor_id is not None:
        stmt = stmt.where(Session.mentor_id == mentor_id)
    by_title: Session | None = await session.scalar(stmt)
    return by_title


async def search_sessions(
    session: AsyncSession,
    term: str,
    *,
    statuses: Sequence[SessionStatus] | None = None,
    mentor_id: int | None = None,
) -> Sequence[Session]:
    stmt = select(Session).order_by(Session.scheduled_end.desc()).limit(AUTOCOMPLETE_LIMIT)
    if term:
        stmt = stmt.where(Session.title.ilike(f"%{term}%"))
    if statuses:
        stmt = stmt.where(Session.status.in_(statuses))
    if mentor_id is not None:
        stmt = stmt.where(Session.mentor_id == mentor_id)
    return (await session.scalars(stmt)).all()


async def latest_session_for_mentor(
    session: AsyncSession, *, mentor_id: int, statuses: Sequence[SessionStatus]
) -> Session | None:
    """The mentor's most recent session in one of ``statuses``.

    Used by ``/session end`` and ``/session close`` when no session is given.
    """
    stmt = (
        select(Session)
        .where(Session.mentor_id == mentor_id, Session.status.in_(statuses))
        .order_by(Session.scheduled_end.desc())
        .limit(1)
    )
    latest: Session | None = await session.scalar(stmt)
    return latest


async def due_scheduled_sessions(session: AsyncSession, *, now: datetime) -> Sequence[Session]:
    """SCHEDULED sessions whose end time has passed -- the cron trigger."""
    stmt = (
        select(Session)
        .where(Session.status == SessionStatus.SCHEDULED, Session.scheduled_end <= now)
        .order_by(Session.scheduled_end)
    )
    return (await session.scalars(stmt)).all()


async def expired_open_sessions(session: AsyncSession, *, now: datetime) -> Sequence[Session]:
    """OPEN sessions whose feedback window has elapsed."""
    stmt = (
        select(Session)
        .where(
            Session.status == SessionStatus.OPEN,
            Session.closes_at.is_not(None),
            Session.closes_at <= now,
        )
        .order_by(Session.closes_at)
    )
    return (await session.scalars(stmt)).all()


def mark_open(training: Session, *, now: datetime, window_hours: int) -> Session:
    """Open the feedback window (pure state transition on a loaded row)."""
    training.status = SessionStatus.OPEN
    training.opened_at = now
    training.closes_at = now + timedelta(hours=window_hours)
    return training


def mark_closed(training: Session, *, now: datetime) -> Session:
    training.status = SessionStatus.CLOSED
    training.closed_at = now
    return training


async def set_prompt_message_id(
    session: AsyncSession, *, session_id: int, message_id: int | None
) -> None:
    await session.execute(
        update(Session).where(Session.id == session_id).values(prompt_message_id=message_id)
    )


# --------------------------------------------------------------------------- #
# Feedback responses
# --------------------------------------------------------------------------- #
async def insert_response(
    session: AsyncSession,
    *,
    session_id: int,
    student_id: int | None,
    student_hash: str,
    rating: int,
    comment: str | None,
) -> FeedbackResponse:
    """Persist one response.

    The (session_id, student_hash) unique constraint is the dedup guarantee;
    a violation is translated into :class:`DuplicateFeedbackError` rather than
    being pre-checked, so two concurrent submissions cannot both slip through.
    """
    response = FeedbackResponse(
        session_id=session_id,
        student_id=student_id,
        student_hash=student_hash,
        rating=rating,
        comment=comment,
    )
    session.add(response)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise DuplicateFeedbackError(
            f"session {session_id} already has a response for that student"
        ) from exc
    return response


async def response_exists(session: AsyncSession, *, session_id: int, student_hash: str) -> bool:
    stmt = (
        select(func.count())
        .select_from(FeedbackResponse)
        .where(
            FeedbackResponse.session_id == session_id, FeedbackResponse.student_hash == student_hash
        )
    )
    return bool(await session.scalar(stmt))


async def count_responses(session: AsyncSession, *, session_id: int) -> int:
    stmt = (
        select(func.count())
        .select_from(FeedbackResponse)
        .where(FeedbackResponse.session_id == session_id)
    )
    return int(await session.scalar(stmt) or 0)


# --------------------------------------------------------------------------- #
# Scopes: a scope is a SELECT of session ids that analytics run over
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class Scope:
    """A named set of sessions to aggregate over."""

    label: str
    stmt: Select[tuple[int]]
    anonymous: bool = False


def _restricted(stmt: Select[tuple[int]], mentor_id: int | None) -> Select[tuple[int]]:
    """Narrow a scope to one mentor's own sessions.

    ``mentor_id=None`` means unrestricted, which is what admins get.
    """
    if mentor_id is None:
        return stmt
    return stmt.where(Session.mentor_id == mentor_id)


def scope_session(training: Session, *, mentor_id: int | None = None) -> Scope:
    return Scope(
        label=f"{training.title} (#{training.id})",
        stmt=_restricted(select(Session.id).where(Session.id == training.id), mentor_id),
        anonymous=training.anonymous,
    )


def scope_cohort(cohort: Cohort, *, mentor_id: int | None = None) -> Scope:
    return Scope(
        label=f"Cohort: {cohort.name}",
        stmt=_restricted(select(Session.id).where(Session.cohort_id == cohort.id), mentor_id),
    )


def scope_module(module: Module, *, mentor_id: int | None = None) -> Scope:
    return Scope(
        label=f"Module: {module.name}",
        stmt=_restricted(select(Session.id).where(Session.module_id == module.id), mentor_id),
    )


def scope_mentor(mentor: Mentor) -> Scope:
    return Scope(
        label=f"Mentor: {mentor.display_name}",
        stmt=select(Session.id).where(Session.mentor_id == mentor.id),
    )


def scope_range(start: datetime, end: datetime, *, mentor_id: int | None = None) -> Scope:
    return Scope(
        label=f"{start:%Y-%m-%d} to {end:%Y-%m-%d}",
        stmt=_restricted(
            select(Session.id).where(Session.scheduled_end >= start, Session.scheduled_end <= end),
            mentor_id,
        ),
    )


async def ratings_in_scope(session: AsyncSession, scope: Scope) -> Sequence[int]:
    stmt = select(FeedbackResponse.rating).where(FeedbackResponse.session_id.in_(scope.stmt))
    return list((await session.scalars(stmt)).all())


async def count_sessions_in_scope(session: AsyncSession, scope: Scope) -> int:
    stmt = select(func.count()).select_from(scope.stmt.subquery())
    return int(await session.scalar(stmt) or 0)


async def expected_responses_in_scope(session: AsyncSession, scope: Scope) -> int:
    """Sum of active enrolments across every session in the scope.

    This is the denominator of the response rate: one expected response per
    active student per session.
    """
    enrolled = (
        select(func.count())
        .select_from(Student)
        .where(Student.cohort_id == Session.cohort_id, Student.active.is_(True))
        .correlate(Session)
        .scalar_subquery()
    )
    stmt = (
        select(func.coalesce(func.sum(enrolled), 0))
        .select_from(Session)
        .where(Session.id.in_(scope.stmt))
    )
    return int(await session.scalar(stmt) or 0)


@dataclass(frozen=True, slots=True)
class ResponseRow:
    """A response prepared for display, with identity already resolved."""

    session_id: int
    session_title: str
    rating: int
    submitted_at: datetime
    comment: str | None
    display_name: str | None
    anonymous: bool


def _display_name(anonymous: bool, name: str | None, discord_user_id: int | None) -> str | None:
    """Never leak identity for anonymous sessions."""
    if anonymous:
        return None
    if name:
        return name
    return f"User {discord_user_id}" if discord_user_id else None


async def recent_responses(
    session: AsyncSession, scope: Scope, *, limit: int = 10
) -> Sequence[ResponseRow]:
    stmt = (
        select(
            FeedbackResponse.session_id,
            Session.title,
            FeedbackResponse.rating,
            FeedbackResponse.submitted_at,
            FeedbackResponse.comment,
            Session.anonymous,
            Student.display_name,
            Student.discord_user_id,
        )
        .join(Session, Session.id == FeedbackResponse.session_id)
        .outerjoin(Student, Student.id == FeedbackResponse.student_id)
        .where(FeedbackResponse.session_id.in_(scope.stmt))
        .order_by(FeedbackResponse.submitted_at.desc(), FeedbackResponse.id.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        ResponseRow(
            session_id=row.session_id,
            session_title=row.title,
            rating=row.rating,
            submitted_at=row.submitted_at,
            comment=row.comment,
            display_name=_display_name(row.anonymous, row.display_name, row.discord_user_id),
            anonymous=row.anonymous,
        )
        for row in rows
    ]


async def comments_in_scope(
    session: AsyncSession, scope: Scope, *, limit: int = 5
) -> Sequence[CommentEntry]:
    rows = await recent_responses(session, scope, limit=limit * 5)
    entries = [
        CommentEntry(
            comment=row.comment,
            submitted_at=row.submitted_at,
            rating=row.rating,
            display_name=row.display_name,
        )
        for row in rows
        if row.comment
    ]
    return entries[:limit]


async def session_has_responses(session: AsyncSession, *, session_id: int) -> bool:
    return await count_responses(session, session_id=session_id) > 0


async def export_rows_for_cohort(session: AsyncSession, *, cohort_id: int) -> Sequence[ExportRow]:
    """Every response for a cohort, flattened for CSV.

    Identity columns are emitted only for identified sessions; the CSV builder
    masks them again for anonymous rows as a second line of defence.
    """
    stmt = (
        select(
            Session.id,
            Session.title,
            Module.name,
            Mentor.display_name,
            Cohort.name,
            Session.scheduled_end,
            Session.anonymous,
            FeedbackResponse.rating,
            FeedbackResponse.comment,
            FeedbackResponse.submitted_at,
            Student.display_name,
            Student.discord_user_id,
        )
        .join(Session, Session.id == FeedbackResponse.session_id)
        .join(Module, Module.id == Session.module_id)
        .join(Mentor, Mentor.id == Session.mentor_id)
        .join(Cohort, Cohort.id == Session.cohort_id)
        .outerjoin(Student, Student.id == FeedbackResponse.student_id)
        .where(Session.cohort_id == cohort_id)
        .order_by(Session.scheduled_end.desc(), FeedbackResponse.submitted_at)
    )
    rows = (await session.execute(stmt)).all()
    return [
        ExportRow(
            session_id=row[0],
            session_title=row[1],
            module=row[2],
            mentor=row[3],
            cohort=row[4],
            scheduled_end=row[5],
            anonymous=row[6],
            rating=row[7],
            comment=row[8],
            submitted_at=row[9],
            student_display_name=None if row[6] else row[10],
            student_discord_id=None if row[6] else row[11],
        )
        for row in rows
    ]


# --------------------------------------------------------------------------- #
# Recurring classes (the timetable)
# --------------------------------------------------------------------------- #
async def create_recurring_class(
    session: AsyncSession,
    *,
    title: str,
    cohort_id: int,
    module_id: int,
    mentor_id: int,
    weekday: int,
    start_time: time,
    duration_minutes: int = 60,
    anonymous: bool = False,
) -> RecurringClass:
    rule = RecurringClass(
        title=title,
        cohort_id=cohort_id,
        module_id=module_id,
        mentor_id=mentor_id,
        weekday=weekday,
        start_time=start_time,
        duration_minutes=duration_minutes,
        anonymous=anonymous,
    )
    session.add(rule)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise DuplicateRecordError(
            "That cohort already has this module timetabled at that day and time."
        ) from exc
    await session.refresh(rule, ["cohort", "module", "mentor"])
    return rule


async def get_recurring_class(session: AsyncSession, rule_id: int) -> RecurringClass | None:
    return await session.get(RecurringClass, rule_id)


async def list_recurring_classes(
    session: AsyncSession,
    *,
    cohort_id: int | None = None,
    mentor_id: int | None = None,
    active_only: bool = True,
) -> Sequence[RecurringClass]:
    stmt = select(RecurringClass).order_by(
        RecurringClass.weekday, RecurringClass.start_time, RecurringClass.id
    )
    if active_only:
        stmt = stmt.where(RecurringClass.active.is_(True))
    if cohort_id is not None:
        stmt = stmt.where(RecurringClass.cohort_id == cohort_id)
    if mentor_id is not None:
        stmt = stmt.where(RecurringClass.mentor_id == mentor_id)
    return (await session.scalars(stmt)).all()


async def search_recurring_classes(
    session: AsyncSession, term: str, *, mentor_id: int | None = None
) -> Sequence[RecurringClass]:
    stmt = (
        select(RecurringClass)
        .where(RecurringClass.active.is_(True))
        .order_by(RecurringClass.weekday, RecurringClass.start_time)
        .limit(AUTOCOMPLETE_LIMIT)
    )
    if term:
        stmt = stmt.where(RecurringClass.title.ilike(f"%{term}%"))
    if mentor_id is not None:
        stmt = stmt.where(RecurringClass.mentor_id == mentor_id)
    return (await session.scalars(stmt)).all()


async def deactivate_recurring_class(session: AsyncSession, *, rule_id: int) -> bool:
    """Stop materialising a class. Sessions already created are untouched."""
    result = cast(
        "CursorResult[Any]",
        await session.execute(
            update(RecurringClass)
            .where(RecurringClass.id == rule_id, RecurringClass.active.is_(True))
            .values(active=False)
        ),
    )
    return bool(result.rowcount)


async def materialised_ends(
    session: AsyncSession, *, rule_id: int, after: datetime, until: datetime
) -> set[datetime]:
    """Timeslots for this rule that already exist, so they are not re-created."""
    stmt = select(Session.scheduled_end).where(
        Session.recurring_class_id == rule_id,
        Session.scheduled_end >= after,
        Session.scheduled_end <= until,
    )
    return {ensure_aware(value) for value in (await session.scalars(stmt)).all()}
