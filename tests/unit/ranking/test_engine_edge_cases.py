import pytest

from yt_intel.ranking.engine import VIDEO_WEIGHTS, Document, RankingEngine, tokenize


@pytest.mark.parametrize(
    "text,tokens",
    [
        ("ＦＵＬＬ café_光—हिन्दी", ("full", "café", "光", "ह", "न", "द")),  # noqa: RUF001
        ("", ()),
        ("ONE..two", ("one", "two")),
    ],
)
def test_unicode_tokenization(text, tokens):
    assert tokenize(text) == tokens


def test_empty_seed_candidates_and_duplicate_exclusion():
    engine = RankingEngine()
    seed = Document("seed", "", "", ())
    item = Document("a", "", "", ())
    assert engine.rank(seed, [], weights=VIDEO_WEIGHTS) == []
    ranked = engine.rank(seed, [seed, item, item], weights=VIDEO_WEIGHTS)
    assert len(ranked) == 1 and ranked[0].score == 0
    assert not ranked[0].top_terms
    assert engine.rank(seed, [item], weights=VIDEO_WEIGHTS, top_k=0) == []
    with pytest.raises(ValueError):
        engine.rank(seed, [item], weights=VIDEO_WEIGHTS, top_k=-1)


def test_missing_seed_tags_redistribute_and_keep_first_duplicate():
    seed = Document("seed", "optics", "lens", (), "27")
    first = Document("a", "optics", "lens", (), "27")
    ranked = RankingEngine().rank(
        seed, [first, Document("a", "unrelated", "", ())], weights=VIDEO_WEIGHTS
    )
    assert ranked[0].score == 1
    assert ranked[0].factors["w_tags"] == 0
    assert ranked[0].factors["w_title"] == pytest.approx(0.5 / 0.85)
