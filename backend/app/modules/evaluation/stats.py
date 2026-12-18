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


@dataclass(frozen=True)
class Agreement:
    """How far two raters (a person and a judge) agree on the same items."""

    items: int
    observed: float  # share of items with the same label
    kappa: float  # Cohen's kappa: agreement beyond what chance alone would give
    low: float  # 95% bootstrap interval of kappa
    high: float


def kappa(first: Sequence[str], second: Sequence[str]) -> float:
    """Cohen's kappa: (observed - expected) / (1 - expected), where expected is the agreement
    of two raters who keep their label shares but choose at random. 1 is full agreement, 0 is
    chance, below 0 worse than chance."""
    if len(first) != len(second) or not first:
        raise ValueError("both raters must label the same items")
    n = len(first)
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / n
    labels = set(first) | set(second)
    expected = sum((first.count(label) / n) * (second.count(label) / n) for label in labels)
    if expected == 1:  # both gave one and the same label to everything
        return 1.0
    return (observed - expected) / (1 - expected)


def agreement(
    first: Sequence[str],
    second: Sequence[str],
    *,
    confidence: float = 0.95,
    resamples: int = 2_000,
    seed: int = 0,
) -> Agreement:
    pairs = list(zip(first, second, strict=True))
    rng = random.Random(seed)  # noqa: S311 - a fixed seed, not a secret
    values = []
    for _ in range(resamples):
        drawn = rng.choices(pairs, k=len(pairs))
        values.append(kappa([a for a, _ in drawn], [b for _, b in drawn]))
    low, high = _percentiles(values, confidence)
    return Agreement(
        items=len(pairs),
        observed=sum(a == b for a, b in pairs) / len(pairs),
        kappa=kappa(first, second),
        low=low,
        high=high,
    )
