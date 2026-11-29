"""Hand-computed metric examples, also collected by the normal tests/ adapter."""

import math

import pytest
from eval.ranking_eval import evaluate, ndcg_at_k, precision_at_k


def test_metric_hand_computed_examples():
    labels = {"a": 3, "b": 2, "c": 0}
    assert precision_at_k(["a", "c"], labels, 5) == 0.2
    expected = (3 + 7 / math.log2(3)) / (7 + 3 / math.log2(3))
    assert ndcg_at_k(["b", "a"], labels, 2) == pytest.approx(expected)
    assert ndcg_at_k(["a", "b"], labels, 10) == 1
    assert ndcg_at_k(["missing"], {}, 5) is None
    with pytest.raises(ValueError):
        precision_at_k(["a", "a"], labels, 5)
    with pytest.raises(ValueError):
        ndcg_at_k(["a"], {"a": -1}, 5)


def test_frozen_synthetic_regression_and_reproducibility():
    results = evaluate()
    assert results == evaluate()
    assert len(results) == 36
    for row in results:
        if row["method"] == "tfidf":
            assert row["precision"] >= (0.8 if row["k"] == 5 else 0.5)
            assert row["ndcg"] >= 0.75
