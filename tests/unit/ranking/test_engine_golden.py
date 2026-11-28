import math

import pytest

from yt_intel.ranking.engine import VIDEO_WEIGHTS, Document, RankingEngine, WeightProfile


def test_single_term_identical_and_disjoint_documents():
    seed = Document("seed", "optics", "light", ("prism",), "27")
    exact = Document("b", "optics", "light", ("prism",), "27")
    disjoint = Document("a", "biology", "cells", ("dna",), "20")
    result = RankingEngine().rank(seed, [disjoint, exact], weights=VIDEO_WEIGHTS)
    assert [(row.id, row.score) for row in result] == [("b", 1.0), ("a", 0.0)]
    assert result[0].factors["title"] == pytest.approx(0.5)


def test_smoothed_idf_and_cosine_against_hand_computed_result():
    seed = Document("seed", "red blue", "", ())
    other = Document("other", "red", "", ())
    result = RankingEngine().rank(seed, [other], weights=WeightProfile(1, 0, 0, 0))[0]
    blue_idf = math.log(3 / 2) + 1
    assert result.score == pytest.approx(1 / math.sqrt(1 + blue_idf**2), abs=1e-12)
    assert result.top_terms == ("red",)
