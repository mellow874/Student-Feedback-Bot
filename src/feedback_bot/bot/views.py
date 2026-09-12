"""The student-facing button and modal.

The button is a :class:`discord.ui.DynamicItem`, so its ``custom_id`` carries
the session id and keeps working after a bot restart -- a prompt DM'd on Friday
is still answerable on Monday without the process holding any state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import discord

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.logging_config import get_logger
from feedback_bot.services.feedback_service import FeedbackError, submit_feedback
from feedback_bot.timeutils import ensure_aware_optional
from feedback_bot.validation import MAX_COMMENT_LENGTH, ValidationError

if TYPE_CHECKING:
    import re

    from feedback_bot.bot.client import FeedbackBot

log = get_logger(__name__)

CUSTOM_ID_PREFIX = "feedback:session:"
MODAL_TITLE_LIMIT = 45


def _bot(interaction: discord.Interaction) -> FeedbackBot:
    return cast("FeedbackBot", interaction.client)


class FeedbackModal(discord.ui.Modal):
    """Collects a 0-10 rating and an optional comment."""

    rating: discord.ui.TextInput[FeedbackModal] = discord.ui.TextInput(
        label="Rating (0-10)",
        placeholder="0 = terrible, 10 = excellent",
        required=True,
        min_length=1,
        max_length=2,
        style=discord.TextStyle.short,
    )
    comment: discord.ui.TextInput[FeedbackModal] = discord.ui.TextInput(
        label="Anything you'd like to add? (optional)",
        placeholder="What worked, what didn't...",
        required=False,
        max_length=MAX_COMMENT_LENGTH,
        style=discord.TextStyle.paragraph,
    )

    def __init__(self, *, session_id: int, session_title: str) -> None:
        title = f"Feedback: {session_title}"
        super().__init__(title=title[:MODAL_TITLE_LIMIT], timeout=600)
        self.session_id = session_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        bot = _bot(interaction)
        user_id = interaction.user.id
        try:
            async with bot.database.session() as db:
                training = await repo.get_session(db, self.session_id)
                if training is None:
                    await interaction.response.send_message(
                        "That session no longer exists.", ephemeral=True
                    )
                    return
                result = await submit_feedback(
                    db,
                    training=training,
                    discord_user_id=user_id,
                    raw_rating=str(self.rating.value),
                    raw_comment=str(self.comment.value) if self.comment.value else None,
                    secret=bot.settings.hash_secret.get_secret_value(),
                )
        except (ValidationError, FeedbackError) as exc:
            message = exc.message if isinstance(exc, FeedbackError) else str(exc)
            log.info(
                "feedback.rejected",
                session_id=self.session_id,
                user_id=user_id,
                reason=type(exc).__name__,
            )
            await interaction.response.send_message(message, ephemeral=True)
            return

        log.info(
            "feedback.stored",
            session_id=result.session_id,
            response_id=result.response_id,
            rating=result.rating,
            anonymous=result.anonymous,
            has_comment=result.has_comment,
            # Never log the submitter for an anonymous session.
            user_id=None if result.anonymous else user_id,
        )
        await interaction.response.send_message(
            f"Thanks! Your rating of **{result.rating}/10** has been recorded."
            + (" It is anonymous." if result.anonymous else ""),
            ephemeral=True,
        )

    async def on_error(  # type: ignore[override]  # matches Modal.on_error, not BaseView's
        self, interaction: discord.Interaction, error: Exception, /
    ) -> None:
        log.exception("feedback.modal_failed", session_id=self.session_id, error=str(error))
        message = "Something went wrong saving your feedback. Please try again shortly."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


class FeedbackButton(
    discord.ui.DynamicItem[discord.ui.Button["discord.ui.View"]],
    template=r"feedback:session:(?P<session_id>[0-9]+)",
):
    """ "Give feedback" button; survives restarts via its custom_id."""

    def __init__(self, session_id: int) -> None:
        self.session_id = session_id
        super().__init__(
            discord.ui.Button(
                label="Give feedback",
                style=discord.ButtonStyle.primary,
                custom_id=f"{CUSTOM_ID_PREFIX}{session_id}",
                emoji="\N{MEMO}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        match: re.Match[str],
        /,
    ) -> FeedbackButton:
        return cls(int(match["session_id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        bot = _bot(interaction)
        async with bot.database.session() as db:
            training = await repo.get_session(db, self.session_id)
            if training is None:
                await interaction.response.send_message(
                    "That session no longer exists.", ephemeral=True
                )
                return
            status = training.status
            title = training.title
            closes_at = ensure_aware_optional(training.closes_at)

        if status is not SessionStatus.OPEN:
            await interaction.response.send_message(
                "Feedback for this session is closed. Thanks anyway!"
                if status is SessionStatus.CLOSED
                else "Feedback for this session isn't open yet.",
                ephemeral=True,
            )
            return
        if closes_at is not None and discord.utils.utcnow() > closes_at:
            await interaction.response.send_message(
                "Feedback for this session has just closed. Thanks anyway!", ephemeral=True
            )
            return

        await interaction.response.send_modal(
            FeedbackModal(session_id=self.session_id, session_title=title)
        )


def feedback_view(session_id: int) -> discord.ui.View:
    """A persistent view holding the feedback button for one session."""
    view = discord.ui.View(timeout=None)
    view.add_item(FeedbackButton(session_id))
    return view
