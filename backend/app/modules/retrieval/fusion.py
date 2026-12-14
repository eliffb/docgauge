from collections.abc import Hashable, Iterable, Sequence

# From the paper that introduced the method (Cormack et al., 2009). A larger value makes the
# first places count less.
RRF_K = 60


def reciprocal_rank_fusion[T: Hashable](rankings: Iterable[Sequence[T]]) -> dict[T, float]:
    """Scores of all items, best first. An item gets 1 / (K + rank) from every list it is in.

    Only ranks are used, because the scores of different searches have different scales.
    """
    scores: dict[T, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (RRF_K + rank)
    # sorted() is stable: of equal items, the one from the earlier list stays first.
    return dict(sorted(scores.items(), key=lambda entry: -entry[1]))
