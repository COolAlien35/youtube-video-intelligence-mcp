"""In-memory performance acceptance; print P50/P95 with pytest -s."""

import math
import random
from statistics import median
from time import perf_counter

import pytest

from yt_intel.ranking.engine import VIDEO_WEIGHTS, Document, RankingEngine

pytestmark = pytest.mark.benchmark


def test_ranking_100_candidates_p95_under_five_seconds():
    rng = random.Random(41)  # noqa: S311 -- fixed synthetic corpus
    vocabulary = ["optics", "lens", "光", "biology", "async", "matrix", "light", "cell"]
    seed = Document("seed", "optics light", "lens optics experiment", ("light",), "27")
    candidates = [
        Document(
            f"SYNV_{i:06}",
            " ".join(rng.choices(vocabulary, k=20)),
            " ".join(rng.choices(vocabulary, k=200)),
            tuple(rng.choices(vocabulary, k=8)),
            "27",
        )
        for i in range(100)
    ]
    engine = RankingEngine()
    engine.rank(seed, candidates, weights=VIDEO_WEIGHTS)
    times = []
    for _ in range(40):
        start = perf_counter()
        result = engine.rank(seed, candidates, weights=VIDEO_WEIGHTS)
        times.append(perf_counter() - start)
        assert len(result) == 10
    p50 = median(times)
    p95 = sorted(times)[math.ceil(0.95 * len(times)) - 1]
    print(f"100 candidates / 40 runs: P50={p50:.6f}s P95={p95:.6f}s")
    assert p95 < 5.0
