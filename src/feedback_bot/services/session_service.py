"""Session lifecycle: open the feedback window, notify students, close and report.

Both the scheduler and the mentor slash commands call into here, so a session
opened by cron behaves identically to one opened by hand.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import discord

from feedback_bot.bot.delivery import DeliveryReport, dispatch_feedback_prompt
from feedback_bot.bot.embeds import summary_embed
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import Session, SessionStatus
from feedback_bot.logging_config import get_logger
from feedback_bot.services.reporting import summarise_session

if TYPE_CHECKING:
    from feedback_bot.bot.client import FeedbackBot

log = get_logger(__name__)


class SessionStateError(RuntimeError):
    """Raised when a lifecycle action does not apply to the session's state."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SessionNotFoundError(SessionStateError):
    def __init__(self) -> None:
        super().__init__("That session could not be found.")


async def open_feedback(
    bot: FeedbackBot, session_id: int, *, now: datetime | None = None
) -> tuple[Session, DeliveryReport]:
    """Move a session to OPEN and prompt every active student in its cohort.

    The transaction is committed before any Discord I/O: a DM round-trip for a
    large cohort can take a while and must not hold a database transaction open.
    """
    moment = now or datetime.now(UTC)
    async with bot.database.session() as db:
        training = await repo.get_session(db, session_id)
        if training is None:
            raise SessionNotFoundError
        if training.status is SessionStatus.OPEN:
            raise SessionStateError(f"Feedback for **{training.title}** is already open.")
        if training.status is SessionStatus.CLOSED:
            raise SessionStateError(
                f"**{training.title}** is already closed; reopening isn't supported."
            )
        repo.mark_open(training, now=moment, window_hours=bot.settings.feedback_window_hours)
        students = list(await repo.list_active_students(db, cohort_id=training.cohort_id))

    log.info(
        "session.opened",
        session_id=training.id,
        title=training.title,
        anonymous=training.anonymous,
        closes_at=training.closes_at.isoformat() if training.closes_at else None,
        students=len(students),
    )

    report = await dispatch_feedback_prompt(
        bot, training, students, fallback_channel_id=bot.settings.fallback_channel_id
    )
    if report.fallback_message_id is not None:
        async with bot.database.session() as db:
            await repo.set_prompt_message_id(
                db, session_id=training.id, message_id=report.fallback_message_id
            )
        training.prompt_message_id = report.fallback_message_id
    return training, report


async def close_feedback(
    bot: FeedbackBot,
    session_id: int,
    *,
    now: datetime | None = None,
    post_report: bool = False,
) -> tuple[Session, discord.Embed]:
    """Close the window, build the summary, optionally post it to mentors."""
    moment = now or datetime.now(UTC)
    async with bot.database.session() as db:
        training = await repo.get_session(db, session_id)
        if training is None:
            raise SessionNotFoundError
        if training.status is SessionStatus.CLOSED:
            raise SessionStateError(f"**{training.title}** is already closed.")
        repo.mark_closed(training, now=moment)
        summary = await summarise_session(
            db, training, min_aggregate_count=bot.settings.min_aggregate_count
        )

    embed = summary_embed(summary, title=f"Feedback closed - {training.title}")
    log.info(
        "session.closed",
        session_id=training.id,
        responses=summary.responses,
        nps=summary.nps.score,
    )
    if post_report:
        await publish_report(bot, embed, session_id=training.id)
    return training, embed


async def publish_report(
    bot: FeedbackBot, embed: discord.Embed, *, session_id: int | None = None
) -> discord.Message | None:
    """Post a summary embed to the configured mentors channel."""
    channel_id = bot.settings.mentors_channel_id
    if channel_id is None:
        log.warning("report.no_channel_configured", session_id=session_id)
        return None
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.HTTPException as exc:
            log.error("report.channel_missing", channel_id=channel_id, error=str(exc))
            return None
    if not isinstance(channel, discord.abc.Messageable):
        log.error("report.channel_not_messageable", channel_id=channel_id)
        return None
    try:
        message = await channel.send(embed=embed)
    except discord.HTTPException as exc:
        log.error("report.send_failed", channel_id=channel_id, error=str(exc))
        return None
    log.info("report.published", channel_id=channel_id, session_id=session_id)
    return message
