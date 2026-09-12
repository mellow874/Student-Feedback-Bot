"""Summary assembly, response rate and the anonymity masking rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from feedback_bot.analytics.summary import (
    CommentEntry,
    build_summary,
    format_count,
    format_nps,
    format_rate,
    render_distribution,
)

NOW = datetime(2026, 9, 12, 12, 0, tzinfo=UTC)


def comment(text: str, minutes_ago: int, name: str | None = "Ada", rating: int = 9) -> CommentEntry:
    return CommentEntry(
        comment=text,
        submitted_at=NOW - timedelta(minutes=minutes_ago),
        rating=rating,
        display_name=name,
    )


def test_response_rate_uses_enrolment_as_denominator():
    summary = build_summary(label="s", ratings=[10, 9, 7], enrolled=12)
    assert summary.responses == 3
    assert summary.response_rate == 25.0


def test_response_rate_rounds_half_up():
    # 5/6 = 83.333...
    summary = build_summary(label="s", ratings=[10] * 5, enrolled=6)
    assert summary.response_rate == 83.3


def test_response_rate_undefined_without_enrolment():
    assert build_summary(label="s", ratings=[10], enrolled=0).response_rate is None


def test_only_five_most_recent_comments_are_kept_newest_first():
    comments = [comment(f"c{i}", minutes_ago=i) for i in range(10)]
    summary = build_summary(label="s", ratings=[9] * 10, comments=comments)
    assert [entry.comment for entry in summary.recent_comments] == ["c0", "c1", "c2", "c3", "c4"]


def test_anonymous_summary_strips_names_from_comments():
    summary = build_summary(
        label="s",
        ratings=[9, 10],
        comments=[comment("great", 1, name="Ada"), comment("ok", 2, name="Grace")],
        anonymous=True,
    )
    assert all(entry.display_name is None for entry in summary.recent_comments)
    assert [entry.comment for entry in summary.recent_comments] == ["great", "ok"]


def test_identified_summary_keeps_names():
    summary = build_summary(label="s", ratings=[9], comments=[comment("great", 1)])
    assert summary.recent_comments[0].display_name == "Ada"


def test_small_counts_are_masked_only_when_anonymous():
    assert format_count(2, anonymous=True) == "<3"
    assert format_count(1, anonymous=True) == "<3"
    assert format_count(3, anonymous=True) == "3"
    assert format_count(0, anonymous=True) == "0"
    assert format_count(2, anonymous=False) == "2"


def test_masking_threshold_is_configurable():
    assert format_count(4, anonymous=True, threshold=5) == "<5"
    assert format_count(5, anonymous=True, threshold=5) == "5"


def test_format_helpers():
    assert format_nps(None) == "n/a"
    assert format_nps(0.0) == "+0.0"
    assert format_nps(-33.3) == "-33.3"
    assert format_rate(None) == "n/a"
    assert format_rate(83.3) == "83.3%"


def test_distribution_render_masks_anonymous_counts():
    summary = build_summary(label="s", ratings=[10, 10, 9, 3], anonymous=True)
    rendered = render_distribution(summary)
    assert "<3" in rendered  # the single 9 and single 3 are masked
    lines = rendered.splitlines()
    assert len(lines) == 11
    assert lines[-1].strip().startswith("10")
