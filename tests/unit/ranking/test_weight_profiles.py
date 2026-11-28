import pytest

from yt_intel.ranking.engine import (
    CHANNEL_WEIGHTS,
    VIDEO_WEIGHTS,
    Document,
    WeightProfile,
    applied_weights,
)


@pytest.mark.parametrize("weights", [VIDEO_WEIGHTS, CHANNEL_WEIGHTS])
def test_active_weights_sum_to_one(weights):
    actual = applied_weights(Document("seed", "Title", "Description", (), None), weights)
    assert sum(actual.values()) == pytest.approx(1)
    assert actual["tags"] == actual["category"] == 0


@pytest.mark.parametrize("values", [(1, 1, 0, 0), (-1, 1, 1, 0), (float("nan"), 0, 0, 1)])
def test_invalid_weight_profiles(values):
    with pytest.raises(ValueError):
        WeightProfile(*values)
