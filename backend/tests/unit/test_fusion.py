import pytest

from app.modules.retrieval.fusion import reciprocal_rank_fusion


def test_scores_worked_out_by_hand() -> None:
    scores = reciprocal_rank_fusion([["a", "b", "c"], ["c", "d"]])

    assert scores == pytest.approx(
        {
            "c": 1 / 63 + 1 / 61,  # third and first: both searches agree on it
            "a": 1 / 61,
            "b": 1 / 62,
            "d": 1 / 62,
        }
    )
    assert list(scores) == ["c", "a", "b", "d"]  # of equal scores, the first list wins


def test_one_or_no_list() -> None:
    assert list(reciprocal_rank_fusion([["b", "a"], []])) == ["b", "a"]
    assert reciprocal_rank_fusion([[], []]) == {}
