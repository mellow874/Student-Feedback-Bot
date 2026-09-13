"""Recurring weekly classes, materialised into sessions.

Revision ID: 0002_recurring_classes
Revises: 0001_initial
Create Date: 2026-09-13 18:54:24.309388

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_recurring_classes"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recurring_classes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("cohort_id", sa.Integer(), nullable=False),
        sa.Column("module_id", sa.Integer(), nullable=False),
        sa.Column("mentor_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("duration_minutes", sa.SmallInteger(), server_default="60", nullable=False),
        sa.Column("anonymous", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "duration_minutes > 0", name=op.f("ck_recurring_classes_duration_positive")
        ),
        sa.CheckConstraint(
            "weekday >= 0 AND weekday <= 6", name=op.f("ck_recurring_classes_weekday_range")
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_recurring_classes_cohort_id_cohorts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["mentor_id"],
            ["mentors.id"],
            name=op.f("fk_recurring_classes_mentor_id_mentors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["module_id"],
            ["modules.id"],
            name=op.f("fk_recurring_classes_module_id_modules"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recurring_classes")),
        sa.UniqueConstraint(
            "cohort_id",
            "module_id",
            "weekday",
            "start_time",
            name="uq_recurring_classes_cohort_module_weekday_start",
        ),
    )
    op.create_index(
        "ix_recurring_classes_active_weekday",
        "recurring_classes",
        ["active", "weekday"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recurring_classes_cohort_id"), "recurring_classes", ["cohort_id"], unique=False
    )
    op.create_index(
        op.f("ix_recurring_classes_mentor_id"), "recurring_classes", ["mentor_id"], unique=False
    )
    op.create_index(
        op.f("ix_recurring_classes_module_id"), "recurring_classes", ["module_id"], unique=False
    )
    op.add_column("sessions", sa.Column("recurring_class_id", sa.Integer(), nullable=True))
    op.create_index(
        op.f("ix_sessions_recurring_class_id"), "sessions", ["recurring_class_id"], unique=False
    )
    op.create_unique_constraint(
        "uq_sessions_recurring_class_id_scheduled_end",
        "sessions",
        ["recurring_class_id", "scheduled_end"],
    )
    op.create_foreign_key(
        op.f("fk_sessions_recurring_class_id_recurring_classes"),
        "sessions",
        "recurring_classes",
        ["recurring_class_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_sessions_recurring_class_id_recurring_classes"), "sessions", type_="foreignkey"
    )
    op.drop_constraint("uq_sessions_recurring_class_id_scheduled_end", "sessions", type_="unique")
    op.drop_index(op.f("ix_sessions_recurring_class_id"), table_name="sessions")
    op.drop_column("sessions", "recurring_class_id")
    op.drop_index(op.f("ix_recurring_classes_module_id"), table_name="recurring_classes")
    op.drop_index(op.f("ix_recurring_classes_mentor_id"), table_name="recurring_classes")
    op.drop_index(op.f("ix_recurring_classes_cohort_id"), table_name="recurring_classes")
    op.drop_index("ix_recurring_classes_active_weekday", table_name="recurring_classes")
    op.drop_table("recurring_classes")
