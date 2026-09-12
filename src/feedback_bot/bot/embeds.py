"""Embed construction. Formatting only -- all numbers come from the pure layer."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import discord

from feedback_bot.analytics.nps import MAX_RATING, MIN_RATING
from feedback_bot.analytics.summary import (
    SessionSummary,
    format_count,
    format_nps,
    format_rate,
    render_distribution,
)
from feedback_bot.db.models import Session
from feedback_bot.db.repositories import ResponseRow
from feedback_bot.timeutils import ensure_aware, ensure_aware_optional

BRAND = discord.Colour(0x5865F2)
GOOD = discord.Colour(0x2ECC71)
WARN = discord.Colour(0xF1C40F)
BAD = discord.Colour(0xE74C3C)
FIELD_LIMIT = 1024


def nps_colour(score: float | None) -> discord.Colour:
    """Colour-code a summary: >=30 good, >=0 warn, negative bad."""
    if score is None:
        return BRAND
    if score >= 30:
        return GOOD
    if score >= 0:
        return WARN
    return BAD


def _truncate(text: str, limit: int = FIELD_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def feedback_prompt_embed(training: Session, *, deadline: datetime | None) -> discord.Embed:
    """The DM (or fallback post) that asks a student for feedback."""
    deadline = ensure_aware_optional(deadline)
    embed = discord.Embed(
        title=f"How was {training.title}?",
        description=(
            "Your mentor would like 20 seconds of your time. "
            "Tap **Give feedback** to rate the session from 0 to 10 and "
            "(optionally) leave a comment."
        ),
        colour=BRAND,
    )
    embed.add_field(name="Module", value=training.module.name, inline=True)
    embed.add_field(name="Mentor", value=training.mentor.display_name, inline=True)
    embed.add_field(name="Cohort", value=training.cohort.name, inline=True)
    if deadline is not None:
        relative = discord.utils.format_dt(deadline, "R")
        absolute = discord.utils.format_dt(deadline, "f")
        embed.add_field(name="Closes", value=f"{relative} ({absolute})", inline=False)
    embed.set_footer(
        text=(
            "Anonymous: your rating is not linked to your name."
            if training.anonymous
            else "Your mentor will see your name alongside this feedback."
        )
    )
    return embed


def summary_embed(
    summary: SessionSummary,
    *,
    title: str | None = None,
    sessions_counted: int | None = None,
) -> discord.Embed:
    """Render a scope summary: counts, response rate, NPS, histogram, comments."""
    embed = discord.Embed(
        title=title or f"Feedback summary - {summary.label}",
        colour=nps_colour(summary.nps.score),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="NPS", value=f"**{format_nps(summary.nps.score)}**", inline=True)
    embed.add_field(name="Responses", value=str(summary.responses), inline=True)
    embed.add_field(
        name="Response rate",
        value=f"{format_rate(summary.response_rate)} of {summary.enrolled}",
        inline=True,
    )

    def masked(count: int) -> str:
        return format_count(
            count, anonymous=summary.anonymous, threshold=summary.min_aggregate_count
        )

    embed.add_field(
        name="Breakdown",
        value=(
            f"Promoters (9-10): **{masked(summary.nps.promoters)}**\n"
            f"Passives (7-8): **{masked(summary.nps.passives)}**\n"
            f"Detractors (0-6): **{masked(summary.nps.detractors)}**"
        ),
        inline=False,
    )

    if summary.responses:
        embed.add_field(
            name=f"Ratings {MIN_RATING}-{MAX_RATING}",
            value=f"```\n{_truncate(render_distribution(summary), FIELD_LIMIT - 10)}\n```",
            inline=False,
        )

    if summary.recent_comments:
        lines: list[str] = []
        for entry in summary.recent_comments:
            who = entry.display_name or "Anonymous"
            stamp = discord.utils.format_dt(ensure_aware(entry.submitted_at), "R")
            lines.append(
                f"**{who}** ({entry.rating}/10, {stamp})\n> {_truncate(entry.comment, 240)}"
            )
        embed.add_field(
            name=f"Recent comments ({len(summary.recent_comments)})",
            value=_truncate("\n\n".join(lines)),
            inline=False,
        )
    else:
        embed.add_field(name="Recent comments", value="_None yet._", inline=False)

    footer = "Computed live from the database."
    if sessions_counted is not None:
        footer = f"{sessions_counted} session(s) - {footer}"
    if summary.anonymous:
        footer += f" Counts under {summary.min_aggregate_count} are masked."
    embed.set_footer(text=footer)
    return embed


def recent_responses_embed(rows: Sequence[ResponseRow], *, label: str) -> discord.Embed:
    """The ``/feedback recent`` listing."""
    embed = discord.Embed(
        title=f"Recent feedback - {label}",
        colour=BRAND,
        timestamp=discord.utils.utcnow(),
    )
    if not rows:
        embed.description = "_No responses yet._"
        return embed

    lines: list[str] = []
    for row in rows:
        who = row.display_name or "Anonymous"
        stamp = discord.utils.format_dt(ensure_aware(row.submitted_at), "f")
        comment = f"\n> {_truncate(row.comment, 200)}" if row.comment else ""
        lines.append(f"**{row.rating}/10** - {who} - {stamp}{comment}")
    embed.description = _truncate("\n".join(lines), 4000)
    embed.set_footer(text=f"{len(rows)} most recent response(s)")
    return embed
