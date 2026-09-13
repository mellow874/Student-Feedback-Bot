"""SQLAlchemy 2.x ORM models.

Naming note: attribute names are snake_case (Python convention); the brief's
camelCase field names map one-to-one (``startDate`` -> ``start_date``).
"""

from __future__ import annotations

from datetime import date, datetime, time
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

HASH_LENGTH = 64  # sha256 hex digest
MAX_COMMENT_LENGTH = 1000


class Base(DeclarativeBase):
    """Declarative base with timezone-aware datetimes by default."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy API
        datetime: DateTime(timezone=True),
        date: Date(),
        time: Time(),
        int: Integer(),
        str: String(),
        bool: Boolean(),
    }


class SessionStatus(StrEnum):
    """Lifecycle of a training session's feedback window."""

    SCHEDULED = "SCHEDULED"
    OPEN = "OPEN"
    CLOSED = "CLOSED"


def _status_column() -> SAEnum:
    """VARCHAR + CHECK rather than a native PG enum, so migrations stay simple."""
    return SAEnum(
        SessionStatus,
        name="session_status",
        native_enum=False,
        length=16,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda enum: [member.value for member in enum],
    )


class Cohort(Base):
    """A group of students moving through the academy together."""

    __tablename__ = "cohorts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    start_date: Mapped[date]
    end_date: Mapped[date | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    modules: Mapped[list[Module]] = relationship(
        back_populates="cohort", cascade="all, delete-orphan"
    )
    students: Mapped[list[Student]] = relationship(
        back_populates="cohort", cascade="all, delete-orphan"
    )
    sessions: Mapped[list[Session]] = relationship(back_populates="cohort")

    def __repr__(self) -> str:
        return f"<Cohort id={self.id} name={self.name!r}>"


class Module(Base):
    """A unit of curriculum inside a cohort."""

    __tablename__ = "modules"
    __table_args__ = (UniqueConstraint("cohort_id", "name", name="uq_modules_cohort_id_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    cohort_id: Mapped[int] = mapped_column(ForeignKey("cohorts.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    cohort: Mapped[Cohort] = relationship(back_populates="modules")
    sessions: Mapped[list[Session]] = relationship(back_populates="module")

    def __repr__(self) -> str:
        return f"<Module id={self.id} name={self.name!r}>"


class Mentor(Base):
    """Someone who runs sessions and reads the feedback."""

    __tablename__ = "mentors"

    id: Mapped[int] = mapped_column(primary_key=True)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    sessions: Mapped[list[Session]] = relationship(back_populates="mentor")

    def __repr__(self) -> str:
        return f"<Mentor id={self.id} name={self.display_name!r}>"


class Student(Base):
    """A student's enrolment in one cohort."""

    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint(
            "discord_user_id", "cohort_id", name="uq_students_discord_user_id_cohort_id"
        ),
        Index("ix_students_cohort_active", "cohort_id", "active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    cohort_id: Mapped[int] = mapped_column(ForeignKey("cohorts.id", ondelete="CASCADE"))
    display_name: Mapped[str | None] = mapped_column(String(80), default=None)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    enrolled_at: Mapped[datetime] = mapped_column(server_default=func.now())

    cohort: Mapped[Cohort] = relationship(back_populates="students")
    responses: Mapped[list[FeedbackResponse]] = relationship(back_populates="student")

    def __repr__(self) -> str:
        return f"<Student id={self.id} discord_user_id={self.discord_user_id}>"


class Session(Base):
    """One scheduled training session and its feedback window."""

    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_status_scheduled_end", "status", "scheduled_end"),
        Index("ix_sessions_status_closes_at", "status", "closes_at"),
        # One session per rule per timeslot: this is what makes materialising
        # the timetable idempotent, however often the sweep runs. NULLs do not
        # collide in PostgreSQL, so hand-made sessions are unaffected.
        UniqueConstraint(
            "recurring_class_id",
            "scheduled_end",
            name="uq_sessions_recurring_class_id_scheduled_end",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    module_id: Mapped[int] = mapped_column(
        ForeignKey("modules.id", ondelete="RESTRICT"), index=True
    )
    mentor_id: Mapped[int] = mapped_column(
        ForeignKey("mentors.id", ondelete="RESTRICT"), index=True
    )
    cohort_id: Mapped[int] = mapped_column(
        ForeignKey("cohorts.id", ondelete="RESTRICT"), index=True
    )
    scheduled_end: Mapped[datetime]
    status: Mapped[SessionStatus] = mapped_column(
        _status_column(),
        default=SessionStatus.SCHEDULED,
        server_default=SessionStatus.SCHEDULED.value,
    )
    anonymous: Mapped[bool] = mapped_column(default=False, server_default="false")
    recurring_class_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_classes.id", ondelete="SET NULL"), default=None, index=True
    )
    prompt_message_id: Mapped[int | None] = mapped_column(BigInteger, default=None)
    opened_at: Mapped[datetime | None] = mapped_column(default=None)
    closes_at: Mapped[datetime | None] = mapped_column(default=None)
    closed_at: Mapped[datetime | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    module: Mapped[Module] = relationship(back_populates="sessions", lazy="joined")
    mentor: Mapped[Mentor] = relationship(back_populates="sessions", lazy="joined")
    cohort: Mapped[Cohort] = relationship(back_populates="sessions", lazy="joined")
    recurring_class: Mapped[RecurringClass | None] = relationship(back_populates="sessions")
    responses: Mapped[list[FeedbackResponse]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Session id={self.id} title={self.title!r} status={self.status}>"


class FeedbackResponse(Base):
    """One student's answer for one session.

    ``student_hash`` is always present -- it is the dedup key. ``student_id``
    is NULL for anonymous sessions, where the link to a student must not exist.
    """

    __tablename__ = "feedback_responses"
    __table_args__ = (
        UniqueConstraint(
            "session_id", "student_hash", name="uq_feedback_responses_session_id_student_hash"
        ),
        CheckConstraint("rating >= 0 AND rating <= 10", name="rating_range"),
        Index("ix_feedback_responses_session_submitted", "session_id", "submitted_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"))
    student_id: Mapped[int | None] = mapped_column(
        ForeignKey("students.id", ondelete="SET NULL"), default=None, index=True
    )
    student_hash: Mapped[str] = mapped_column(String(HASH_LENGTH))
    rating: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str | None] = mapped_column(String(MAX_COMMENT_LENGTH), default=None)
    submitted_at: Mapped[datetime] = mapped_column(server_default=func.now())

    session: Mapped[Session] = relationship(back_populates="responses")
    student: Mapped[Student | None] = relationship(back_populates="responses")

    def __repr__(self) -> str:
        return f"<FeedbackResponse id={self.id} session_id={self.session_id} rating={self.rating}>"


class RecurringClass(Base):
    """A weekly class on the timetable.

    "2026-cs-jan, Week 1, Mentor A, Mondays 10:00, one hour." The scheduler
    turns each of these into real sessions shortly before they end, so nobody
    has to create a session by hand every week.
    """

    __tablename__ = "recurring_classes"
    __table_args__ = (
        UniqueConstraint(
            "cohort_id",
            "module_id",
            "weekday",
            "start_time",
            name="uq_recurring_classes_cohort_module_weekday_start",
        ),
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="weekday_range"),
        CheckConstraint("duration_minutes > 0", name="duration_positive"),
        Index("ix_recurring_classes_active_weekday", "active", "weekday"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    cohort_id: Mapped[int] = mapped_column(ForeignKey("cohorts.id", ondelete="CASCADE"), index=True)
    module_id: Mapped[int] = mapped_column(ForeignKey("modules.id", ondelete="CASCADE"), index=True)
    mentor_id: Mapped[int] = mapped_column(
        ForeignKey("mentors.id", ondelete="RESTRICT"), index=True
    )
    weekday: Mapped[int] = mapped_column(SmallInteger)  # Monday = 0
    start_time: Mapped[time]
    duration_minutes: Mapped[int] = mapped_column(SmallInteger, default=60, server_default="60")
    anonymous: Mapped[bool] = mapped_column(default=False, server_default="false")
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    cohort: Mapped[Cohort] = relationship(lazy="joined")
    module: Mapped[Module] = relationship(lazy="joined")
    mentor: Mapped[Mentor] = relationship(lazy="joined")
    sessions: Mapped[list[Session]] = relationship(back_populates="recurring_class")

    def __repr__(self) -> str:
        return (
            f"<RecurringClass id={self.id} cohort_id={self.cohort_id} "
            f"weekday={self.weekday} start={self.start_time}>"
        )
