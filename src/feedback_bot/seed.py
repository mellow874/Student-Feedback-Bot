"""Local demo seed: one cohort, module, mentor, session and three students.

Run it after ``alembic upgrade head``::

    uv run python -m feedback_bot.seed

Discord IDs come from ``SEED_MENTOR_ID`` and ``SEED_STUDENT_IDS`` (comma
separated) when set, so the demo can DM real accounts; otherwise placeholder
IDs are used and the delivery step will simply log failures.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta

from feedback_bot.config import get_settings
from feedback_bot.db import repositories as repo
from feedback_bot.db.engine import Database
from feedback_bot.logging_config import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_MENTOR_ID = 100000000000000001
DEFAULT_STUDENT_IDS = (100000000000000002, 100000000000000003, 100000000000000004)

COHORT_NAME = "Demo Cohort"
MODULE_NAME = "Async Python"
SESSION_TITLE = "Intro to asyncio"


def _ids_from_env(name: str, fallback: tuple[int, ...]) -> tuple[int, ...]:
    raw = os.getenv(name, "")
    values = tuple(int(part.strip()) for part in raw.split(",") if part.strip().isdigit())
    return values or fallback


async def seed() -> None:
    settings = get_settings()
    database = Database.from_url(settings.database_url)
    mentor_id = _ids_from_env("SEED_MENTOR_ID", (DEFAULT_MENTOR_ID,))[0]
    student_ids = _ids_from_env("SEED_STUDENT_IDS", DEFAULT_STUDENT_IDS)

    try:
        async with database.session() as db:
            cohort = await repo.find_cohort(db, COHORT_NAME)
            if cohort is None:
                cohort = await repo.create_cohort(
                    db,
                    name=COHORT_NAME,
                    start_date=(datetime.now(UTC) - timedelta(days=14)).date(),
                    end_date=(datetime.now(UTC) + timedelta(days=60)).date(),
                )

            module = await repo.find_module(db, MODULE_NAME, cohort_id=cohort.id)
            if module is None:
                module = await repo.create_module(db, name=MODULE_NAME, cohort_id=cohort.id)

            mentor = await repo.get_mentor_by_discord_id(db, mentor_id)
            if mentor is None:
                mentor = await repo.create_mentor(
                    db, discord_user_id=mentor_id, display_name="Demo Mentor"
                )

            for index, student_id in enumerate(student_ids, start=1):
                await repo.enrol_student(
                    db,
                    discord_user_id=student_id,
                    cohort_id=cohort.id,
                    display_name=f"Demo Student {index}",
                )

            existing = await repo.find_session(db, SESSION_TITLE)
            if existing is None:
                # Ends in two minutes, so the scheduler opens feedback while
                # you watch the logs.
                training = await repo.create_session(
                    db,
                    title=SESSION_TITLE,
                    module_id=module.id,
                    mentor_id=mentor.id,
                    cohort_id=cohort.id,
                    scheduled_end=datetime.now(UTC) + timedelta(minutes=2),
                    anonymous=False,
                )
            else:
                training = existing

            log.info(
                "seed.completed",
                cohort_id=cohort.id,
                module_id=module.id,
                mentor_id=mentor.id,
                session_id=training.id,
                students=len(student_ids),
            )
            print(
                f"Seeded cohort #{cohort.id} '{cohort.name}', module #{module.id}, "
                f"mentor #{mentor.id}, session #{training.id} '{training.title}' "
                f"(ends {training.scheduled_end:%Y-%m-%d %H:%M %Z}), "
                f"{len(student_ids)} student(s)."
            )
    finally:
        await database.dispose()


def main() -> None:
    settings = get_settings()
    configure_logging(level=settings.log_level, json_output=False)
    asyncio.run(seed())


if __name__ == "__main__":
    main()
