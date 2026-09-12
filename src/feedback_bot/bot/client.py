"""The bot client: intents, command registration, error handling, shutdown."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from feedback_bot.bot.checks import NotPermitted
from feedback_bot.bot.cogs import ALL_GROUPS
from feedback_bot.bot.common import CommandError
from feedback_bot.bot.views import FeedbackButton
from feedback_bot.config import Settings
from feedback_bot.db.engine import Database
from feedback_bot.logging_config import get_logger
from feedback_bot.scheduler.jobs import FeedbackScheduler
from feedback_bot.services.feedback_service import FeedbackError
from feedback_bot.services.session_service import SessionStateError
from feedback_bot.validation import ValidationError

log = get_logger(__name__)

GENERIC_ERROR = "Something went wrong running that command. The team has been notified."


def build_intents() -> discord.Intents:
    """Exactly the intents the bot needs: Guilds, GuildMembers, DirectMessages."""
    intents = discord.Intents.none()
    intents.guilds = True
    intents.members = True
    intents.dm_messages = True
    return intents


class FeedbackCommandTree(app_commands.CommandTree["FeedbackBot"]):
    """Turns command failures into one ephemeral, user-readable reply."""

    async def on_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        message: str
        if isinstance(original, NotPermitted | CommandError | FeedbackError | SessionStateError):
            message = original.message
        elif isinstance(original, ValidationError):
            message = str(original)
        elif isinstance(original, app_commands.CommandOnCooldown):
            message = f"Slow down a moment - try again in {original.retry_after:.0f}s."
        elif isinstance(original, app_commands.CheckFailure):
            message = "You don't have permission to use that command."
        else:
            log.exception(
                "command.failed",
                command=interaction.command.qualified_name if interaction.command else None,
                user_id=interaction.user.id,
                error=str(original),
            )
            message = GENERIC_ERROR

        log.info(
            "command.rejected",
            command=interaction.command.qualified_name if interaction.command else None,
            user_id=interaction.user.id,
            reason=type(original).__name__,
        )
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            log.warning("command.error_reply_failed", user_id=interaction.user.id)


class FeedbackBot(commands.Bot):
    """discord.py client wired to the database, the scheduler and the commands."""

    def __init__(self, settings: Settings, database: Database) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            tree_cls=FeedbackCommandTree,
            intents=build_intents(),
            help_command=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
        )
        self.settings = settings
        self.database = database
        self.scheduler = FeedbackScheduler(self)

    # -- lifecycle ---------------------------------------------------------- #
    async def setup_hook(self) -> None:
        # Makes every "Give feedback" button work after a restart.
        self.add_dynamic_items(FeedbackButton)

        guild = discord.Object(id=self.settings.guild_id)
        for group in ALL_GROUPS:
            self.tree.add_command(group, guild=guild)
        synced = await self.tree.sync(guild=guild)
        log.info(
            "commands.synced",
            guild_id=self.settings.guild_id,
            commands=[command.name for command in synced],
        )

        self.scheduler.start()

    async def on_ready(self) -> None:
        user = self.user
        log.info(
            "bot.ready",
            user=str(user) if user else None,
            user_id=user.id if user else None,
            guilds=len(self.guilds),
            timezone=self.settings.timezone,
        )
        if not self.guilds:
            # Nothing to do until someone invites it; make that easy to fix.
            log.warning("bot.not_in_any_guild", invite_url=self.settings.invite_url)

    async def on_resumed(self) -> None:
        log.info("bot.resumed")

    async def on_disconnect(self) -> None:
        # discord.py reconnects on its own; this is purely observability.
        log.warning("bot.disconnected")

    async def on_error(self, event_method: str, /, *args: object, **kwargs: object) -> None:
        log.exception("bot.event_failed", discord_event=event_method)

    async def close(self) -> None:
        """Stop the scheduler and the pool, then hand over to discord.py."""
        log.info("bot.shutting_down")
        await self.scheduler.shutdown()
        await super().close()
        await self.database.dispose()
        log.info("bot.shutdown_complete")
