"""Entry point: ``python -m feedback_bot`` (or the ``feedback-bot`` script)."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys

from pydantic import ValidationError

from feedback_bot.bot.client import FeedbackBot
from feedback_bot.config import Settings, get_settings
from feedback_bot.db.engine import Database
from feedback_bot.logging_config import configure_logging, get_logger

log = get_logger(__name__)


def _install_signal_handlers(loop: asyncio.AbstractEventLoop, bot: FeedbackBot) -> None:
    """Close the bot cleanly on SIGINT/SIGTERM (docker stop sends SIGTERM).

    Windows has no ``add_signal_handler``; there KeyboardInterrupt in ``main``
    performs the same shutdown.
    """

    def _request_shutdown(sig: signal.Signals) -> None:
        log.info("bot.signal_received", signal=sig.name)
        loop.create_task(bot.close())

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, AttributeError):
            loop.add_signal_handler(sig, _request_shutdown, sig)


async def run(settings: Settings) -> None:
    database = Database.from_url(settings.database_url)
    bot = FeedbackBot(settings, database)
    _install_signal_handlers(asyncio.get_running_loop(), bot)
    async with bot:
        # discord.py owns reconnection; reconnect=True is its default and is
        # left alone deliberately.
        await bot.start(settings.discord_token.get_secret_value(), reconnect=True)


def load_settings() -> Settings:
    """Load configuration, failing with a readable message rather than a traceback."""
    try:
        return get_settings()
    except ValidationError as exc:
        missing = ", ".join(
            str(error["loc"][0]).upper() for error in exc.errors() if error["type"] == "missing"
        )
        detail = f"missing/invalid: {missing}" if missing else str(exc)
        print(f"Configuration error - {detail}", file=sys.stderr)
        print(
            "Copy .env.example to .env and fill it in (see README.md).",
            file=sys.stderr,
        )
        raise SystemExit(2) from exc


def main() -> None:
    settings = load_settings()
    configure_logging(level=settings.log_level, json_output=settings.log_json)
    log.info("bot.starting", timezone=settings.timezone, guild_id=settings.guild_id)
    try:
        asyncio.run(run(settings))
    except KeyboardInterrupt:
        log.info("bot.interrupted")


if __name__ == "__main__":
    main()
