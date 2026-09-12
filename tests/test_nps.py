"""NPS arithmetic, including the edge cases the brief calls out."""

from __future__ import annotations

import pytest

from feedback_bot.analytics.nps import (
    Bucket,
    classify,
    compute_nps,
    rating_distribution,
)


@pytest.mark.parametrize(
    ("rating", "expected"),
    [
        (0, Bucket.DETRACTOR),
        (6, Bucket.DETRACTOR),
        (7, Bucket.PASSIVE),
        (8, Bucket.PASSIVE),
        (9, Bucket.PROMOTER),
        (10, Bucket.PROMOTER),
    ],
)
def test_classify_boundaries(rating, expected):
    assert classify(rating) is expected


@pytest.mark.parametrize("rating", [-1, 11, 100])
def test_classify_rejects_out_of_range(rating):
    with pytest.raises(ValueError, match="between 0 and 10"):
        classify(rating)


def test_zero_responses_has_no_score():
    result = compute_nps([])
    assert result.responses == 0
    assert result.score is None
    assert result.promoter_pct is None


def test_all_passives_scores_zero():
    result = compute_nps([7, 7, 8, 8, 7])
    assert result.passives == 5
    assert result.promoters == result.detractors == 0
    assert result.score == 0.0


def test_all_promoters_scores_100():
    assert compute_nps([9, 10, 10]).score == 100.0


def test_all_detractors_scores_minus_100():
    assert compute_nps([0, 3, 6]).score == -100.0


def test_mixed_ratings_round_to_one_decimal():
    # 3 promoters (42.857%), 2 passives, 2 detractors (28.571%) of 7.
    result = compute_nps([10, 10, 9, 7, 8, 6, 0])
    assert (result.promoters, result.passives, result.detractors) == (3, 2, 2)
    assert result.score == 14.3


def test_rounding_is_half_up_not_bankers():
    # 7 promoters, 3 detractors, 10 passives: 35% - 15% = 20.0 exactly.
    assert compute_nps([10] * 7 + [0] * 3 + [7] * 10).score == 20.0
    # 17 promoters of 40, 6 detractors: 42.5% - 15% = 27.5.
    assert compute_nps([10] * 17 + [0] * 6 + [7] * 17).score == 27.5
    # 1 promoter, 2 detractors of 3 -> -33.333... -> -33.3
    assert compute_nps([10, 0, 0]).score == -33.3
    # 2 promoters, 1 detractor of 3 -> 33.333... -> 33.3
    assert compute_nps([10, 10, 0]).score == 33.3


def test_percentages_are_reported_per_bucket():
    result = compute_nps([10, 10, 7, 0])
    assert result.promoter_pct == 50.0
    assert result.passive_pct == 25.0
    assert result.detractor_pct == 25.0


def test_distribution_covers_every_rating():
    distribution = rating_distribution([10, 10, 4])
    assert distribution[10] == 2
    assert distribution[4] == 1
    assert set(distribution) == set(range(11))
    assert sum(distribution.values()) == 3


def test_distribution_rejects_out_of_range():
    with pytest.raises(ValueError, match="between 0 and 10"):
        rating_distribution([5, 12])
