"""Initial schema: cohorts, modules, mentors, students, sessions, feedback.

Revision ID: 0001_initial
Revises:
Create Date: 2026-09-12 14:02:31.775741

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cohorts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cohorts")),
        sa.UniqueConstraint("name", name=op.f("uq_cohorts_name")),
    )
    op.create_table(
        "mentors",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("discord_user_id", sa.BigInteger(), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mentors")),
        sa.UniqueConstraint("discord_user_id", name=op.f("uq_mentors_discord_user_id")),
    )
    op.create_table(
        "modules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("cohort_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_modules_cohort_id_cohorts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_modules")),
        sa.UniqueConstraint("cohort_id", "name", name="uq_modules_cohort_id_name"),
    )
    op.create_index(op.f("ix_modules_cohort_id"), "modules", ["cohort_id"], unique=False)
    op.create_table(
        "students",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("discord_user_id", sa.BigInteger(), nullable=False),
        sa.Column("cohort_id", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=True),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "enrolled_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_students_cohort_id_cohorts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_students")),
        sa.UniqueConstraint(
            "discord_user_id", "cohort_id", name="uq_students_discord_user_id_cohort_id"
        ),
    )
    op.create_index("ix_students_cohort_active", "students", ["cohort_id", "active"], unique=False)
    op.create_index(
        op.f("ix_students_discord_user_id"), "students", ["discord_user_id"], unique=False
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("module_id", sa.Integer(), nullable=False),
        sa.Column("mentor_id", sa.Integer(), nullable=False),
        sa.Column("cohort_id", sa.Integer(), nullable=False),
        sa.Column("scheduled_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "SCHEDULED",
                "OPEN",
                "CLOSED",
                name="session_status",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            server_default="SCHEDULED",
            nullable=False,
        ),
        sa.Column("anonymous", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("prompt_message_id", sa.BigInteger(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_sessions_cohort_id_cohorts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["mentor_id"],
            ["mentors.id"],
            name=op.f("fk_sessions_mentor_id_mentors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["module_id"],
            ["modules.id"],
            name=op.f("fk_sessions_module_id_modules"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
    )
    op.create_index(op.f("ix_sessions_cohort_id"), "sessions", ["cohort_id"], unique=False)
    op.create_index(op.f("ix_sessions_mentor_id"), "sessions", ["mentor_id"], unique=False)
    op.create_index(op.f("ix_sessions_module_id"), "sessions", ["module_id"], unique=False)
    op.create_index(
        "ix_sessions_status_closes_at", "sessions", ["status", "closes_at"], unique=False
    )
    op.create_index(
        "ix_sessions_status_scheduled_end", "sessions", ["status", "scheduled_end"], unique=False
    )
    op.create_table(
        "feedback_responses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=True),
        sa.Column("student_hash", sa.String(length=64), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.String(length=1000), nullable=True),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "rating >= 0 AND rating <= 10", name=op.f("ck_feedback_responses_rating_range")
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_feedback_responses_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"],
            ["students.id"],
            name=op.f("fk_feedback_responses_student_id_students"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback_responses")),
        sa.UniqueConstraint(
            "session_id", "student_hash", name="uq_feedback_responses_session_id_student_hash"
        ),
    )
    op.create_index(
        "ix_feedback_responses_session_submitted",
        "feedback_responses",
        ["session_id", "submitted_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_feedback_responses_student_id"), "feedback_responses", ["student_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_feedback_responses_student_id"), table_name="feedback_responses")
    op.drop_index("ix_feedback_responses_session_submitted", table_name="feedback_responses")
    op.drop_table("feedback_responses")
    op.drop_index("ix_sessions_status_scheduled_end", table_name="sessions")
    op.drop_index("ix_sessions_status_closes_at", table_name="sessions")
    op.drop_index(op.f("ix_sessions_module_id"), table_name="sessions")
    op.drop_index(op.f("ix_sessions_mentor_id"), table_name="sessions")
    op.drop_index(op.f("ix_sessions_cohort_id"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_index(op.f("ix_students_discord_user_id"), table_name="students")
    op.drop_index("ix_students_cohort_active", table_name="students")
    op.drop_table("students")
    op.drop_index(op.f("ix_modules_cohort_id"), table_name="modules")
    op.drop_table("modules")
    op.drop_table("mentors")
    op.drop_table("cohorts")
