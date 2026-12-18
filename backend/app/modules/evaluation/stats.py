"""How sure a share measured on a few questions is, and whether one setting beats another.

With 40 questions one question is 2.5 points, and a share near 50% has a 95% interval of about
±15 points. Both functions use the bootstrap: draw the questions again with replacement many
times, compute the number each time, and take the middle 95% of the results.

Two settings are compared on the same questions (paired): the difference is computed per
question, so that easy and hard questions do not count as noise. If the interval of the
difference contains zero, the measurement does not say which setting is better.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass

RESAMPLES = 10_000


def _percentiles(values: list[float], confidence: float) -> tuple[float, float]:
    values.sort()
    tail = (1 - confidence) / 2
    low = values[int(tail * (len(values) - 1))]
    high = values[round((1 - tail) * (len(values) - 1))]
    return low, high


def interval(
    values: Sequence[float],
    *,
    confidence: float = 0.95,
    resamples: int = RESAMPLES,
    seed: int = 0,
) -> tuple[float, float]:
    """Bootstrap interval of the mean. True and False count as 1 and 0."""
    if not values:
        raise ValueError("no values")
    # Not for secrets: a fixed seed, so that the same report gives the same interval.
    rng = random.Random(seed)  # noqa: S311
    n = len(values)
    means = [sum(rng.choices(values, k=n)) / n for _ in range(resamples)]
    return _percentiles(means, confidence)


@dataclass(frozen=True)
class Difference:
    """second minus first, per question, averaged."""

    mean: float
    low: float
    high: float
    questions: int
    better: int  # questions where the second is better
    worse: int

    @property
    def decided(self) -> bool:
        return self.low > 0 or self.high < 0


def paired(
    first: Sequence[float],
    second: Sequence[float],
    *,
    confidence: float = 0.95,
    resamples: int = RESAMPLES,
    seed: int = 0,
) -> Difference:
    if len(first) != len(second):
        raise ValueError("both settings must have the same questions")
    differences = [float(b) - float(a) for a, b in zip(first, second, strict=True)]
    low, high = interval(differences, confidence=confidence, resamples=resamples, seed=seed)
    return Difference(
        mean=sum(differences) / len(differences),
        low=low,
        high=high,
        questions=len(differences),
        better=sum(d > 0 for d in differences),
        worse=sum(d < 0 for d in differences),
    )
