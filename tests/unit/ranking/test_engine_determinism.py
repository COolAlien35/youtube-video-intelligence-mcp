import random

from yt_intel.ranking.engine import VIDEO_WEIGHTS, Document, RankingEngine


def test_shuffling_and_ties_have_identical_output():
    seed = Document("seed", "光 optics", "light prism", ("lens",), "27")
    pool = [Document(f"id_{i:02}", "光 optics", "light prism", ("lens",), "27") for i in range(20)]
    engine = RankingEngine()
    expected = engine.rank(seed, pool, weights=VIDEO_WEIGHTS)
    rng = random.Random(13)  # noqa: S311 -- deterministic shuffle test
    for _ in range(20):
        rng.shuffle(pool)
        assert engine.rank(seed, pool, weights=VIDEO_WEIGHTS) == expected
    assert [item.id for item in expected] == sorted(item.id for item in expected)
