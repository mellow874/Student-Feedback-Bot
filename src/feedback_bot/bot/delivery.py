"""Delivering the feedback prompt to students.

DMs first; a channel post is the fallback when a student has DMs closed. Every
failure is logged with the reason so nobody silently misses a prompt.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import discord

from feedback_bot.bot.embeds import feedback_prompt_embed
from feedback_bot.bot.views import feedback_view
from feedback_bot.db.models import Session, Student
from feedback_bot.logging_config import get_logger

if TYPE_CHECKING:
    from feedback_bot.bot.client import FeedbackBot

log = get_logger(__name__)


@dataclass(slots=True)
class DeliveryReport:
    """Outcome of one prompt dispatch."""

    session_id: int
    attempted: int = 0
    delivered: int = 0
    failures: list[tuple[int, str]] = field(default_factory=list)
    fallback_used: bool = False
    fallback_message_id: int | None = None

    @property
    def failed(self) -> int:
        return len(self.failures)

    def summary(self) -> str:
        parts = [f"DM'd {self.delivered}/{self.attempted} student(s)"]
        if self.failures:
            parts.append(f"{self.failed} DM failure(s)")
        if self.fallback_used:
            parts.append("posted a channel fallback")
        return "; ".join(parts) + "."


async def _resolve_user(bot: FeedbackBot, discord_user_id: int) -> discord.User | None:
    user = bot.get_user(discord_user_id)
    if user is not None:
        return user
    try:
        return await bot.fetch_user(discord_user_id)
    except discord.HTTPException as exc:
        log.warning("delivery.user_unresolved", user_id=discord_user_id, error=str(exc))
        return None


async def dispatch_feedback_prompt(
    bot: FeedbackBot,
    training: Session,
    students: Sequence[Student],
    *,
    fallback_channel_id: int | None = None,
) -> DeliveryReport:
    """DM every active student; fall back to a channel post for the rest."""
    report = DeliveryReport(session_id=training.id, attempted=len(students))
    embed = feedback_prompt_embed(training, deadline=training.closes_at)
    view = feedback_view(training.id)

    for student in students:
        user = await _resolve_user(bot, student.discord_user_id)
        if user is None:
            report.failures.append((student.discord_user_id, "user not found"))
            continue
        try:
            await user.send(embed=embed, view=view)
        except discord.Forbidden:
            report.failures.append((student.discord_user_id, "DMs closed"))
            log.warning(
                "delivery.dm_forbidden", session_id=training.id, user_id=student.discord_user_id
            )
        except discord.HTTPException as exc:
            report.failures.append((student.discord_user_id, f"http {exc.status}"))
            log.warning(
                "delivery.dm_failed",
                session_id=training.id,
                user_id=student.discord_user_id,
                error=str(exc),
            )
        else:
            report.delivered += 1

    if report.failures and fallback_channel_id is not None:
        message = await _post_fallback(bot, training, report, fallback_channel_id, embed, view)
        if message is not None:
            report.fallback_used = True
            report.fallback_message_id = message.id

    log.info(
        "delivery.completed",
        session_id=training.id,
        attempted=report.attempted,
        delivered=report.delivered,
        failed=report.failed,
        fallback_used=report.fallback_used,
    )
    return report


async def _post_fallback(
    bot: FeedbackBot,
    training: Session,
    report: DeliveryReport,
    channel_id: int,
    embed: discord.Embed,
    view: discord.ui.View,
) -> discord.Message | None:
    """Post one shared prompt mentioning the students we could not DM."""
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.HTTPException as exc:
            log.error("delivery.fallback_channel_missing", channel_id=channel_id, error=str(exc))
            return None
    if not isinstance(channel, discord.abc.Messageable):
        log.error("delivery.fallback_channel_not_messageable", channel_id=channel_id)
        return None

    mentions = " ".join(f"<@{user_id}>" for user_id, _ in report.failures)
    content = (
        f"{mentions}\nWe couldn't DM you about **{training.title}** "
        "(your DMs are closed). You can still give feedback here:"
    )
    try:
        return await channel.send(content=content, embed=embed, view=view)
    except discord.HTTPException as exc:
        log.error("delivery.fallback_failed", channel_id=channel_id, error=str(exc))
        return None
