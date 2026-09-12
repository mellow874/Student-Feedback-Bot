"""Net Promoter Score arithmetic.

Pure functions only -- no Discord, no database, no clock.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

MIN_RATING = 0
MAX_RATING = 10
DETRACTOR_MAX = 6
PROMOTER_MIN = 9


class Bucket(StrEnum):
    """The three NPS buckets."""

    DETRACTOR = "detractor"
    PASSIVE = "passive"
    PROMOTER = "promoter"


def classify(rating: int) -> Bucket:
    """Map a 0-10 rating onto its NPS bucket.

    Raises:
        ValueError: if the rating falls outside 0-10.
    """
    if not MIN_RATING <= rating <= MAX_RATING:
        raise ValueError(f"rating must be between {MIN_RATING} and {MAX_RATING}, got {rating!r}")
    if rating <= DETRACTOR_MAX:
        return Bucket.DETRACTOR
    if rating >= PROMOTER_MIN:
        return Bucket.PROMOTER
    return Bucket.PASSIVE


@dataclass(frozen=True, slots=True)
class NpsResult:
    """Outcome of an NPS calculation over a set of ratings."""

    responses: int
    promoters: int
    passives: int
    detractors: int
    score: float | None

    @property
    def promoter_pct(self) -> float | None:
        return _percentage(self.promoters, self.responses)

    @property
    def passive_pct(self) -> float | None:
        return _percentage(self.passives, self.responses)

    @property
    def detractor_pct(self) -> float | None:
        return _percentage(self.detractors, self.responses)


def _percentage(part: int, whole: int) -> float | None:
    if whole <= 0:
        return None
    return _round_one(Decimal(part) * 100 / Decimal(whole))


def _round_one(value: Decimal) -> float:
    """Round half-up to one decimal place.

    ``round()`` uses banker's rounding, which would turn 42.85 into 42.8; NPS
    is reported to the business so half-up is the expected behaviour.
    """
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def compute_nps(ratings: Iterable[int]) -> NpsResult:
    """Compute NPS = %promoters - %detractors, rounded to one decimal.

    With zero responses the score is ``None`` (undefined, not 0.0) so callers
    can render "n/a" rather than implying a neutral result.
    """
    promoters = passives = detractors = 0
    for rating in ratings:
        match classify(rating):
            case Bucket.PROMOTER:
                promoters += 1
            case Bucket.PASSIVE:
                passives += 1
            case Bucket.DETRACTOR:
                detractors += 1

    responses = promoters + passives + detractors
    if responses == 0:
        return NpsResult(0, 0, 0, 0, None)

    score = _round_one((Decimal(promoters) - Decimal(detractors)) * 100 / Decimal(responses))
    return NpsResult(
        responses=responses,
        promoters=promoters,
        passives=passives,
        detractors=detractors,
        score=score,
    )


def rating_distribution(ratings: Iterable[int]) -> Mapping[int, int]:
    """Count each rating 0-10; every key is present even when its count is 0."""
    counts = dict.fromkeys(range(MIN_RATING, MAX_RATING + 1), 0)
    for rating in ratings:
        if not MIN_RATING <= rating <= MAX_RATING:
            raise ValueError(
                f"rating must be between {MIN_RATING} and {MAX_RATING}, got {rating!r}"
            )
        counts[rating] += 1
    return counts
