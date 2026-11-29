from dataclasses import FrozenInstanceError, replace

import pytest

from yt_intel.common.errors import ConstraintViolationError
from yt_intel.playlists import PlaylistCandidate, PlaylistConstraints, filter_candidates


def candidate(index, duration=1200, language="en", relevance=1.0):
    return PlaylistCandidate(
        f"SYNV_{index:06}", "synthetic", "synthetic", duration, language, relevance
    )


def test_exact_total_video_boundaries_skip_overflow_and_keep_relevance_order():
    rows = [candidate(i, relevance=20 - i) for i in range(6)]
    rows += [candidate(6, 1201), candidate(7, None), candidate(8, 500)]
    result = filter_candidates(
        rows, PlaylistConstraints(max_total_seconds=7200, max_video_seconds=1200)
    )
    assert [item.video_id for item in result.selected] == [item.video_id for item in rows[:6]]
    assert result.total_known_seconds == 7200
    assert dict(result.excluded) == {
        "SYNV_000006": "video_too_long",
        "SYNV_000007": "duration_unknown",
        "SYNV_000008": "total_cap_reached",
    }
    later_short = filter_candidates(
        [candidate(1, 80, relevance=3), candidate(2, 50, relevance=2), candidate(3, 20)],
        PlaylistConstraints(max_total_seconds=100),
    )
    assert [item.duration_seconds for item in later_short.selected] == [80, 20]


@pytest.mark.parametrize("language", [None, "", "und", "UND", "en--US"])
def test_strict_unknown_language(language):
    result = filter_candidates(
        [candidate(1, language=language)], PlaylistConstraints(language="en")
    )
    assert result.excluded == (("SYNV_000001", "language_unknown"),)


def test_language_primary_tag_and_no_unset_filter_exclusions():
    rows = [candidate(1, None, "en-US"), candidate(2, None, "FR"), candidate(3, None, None)]
    free = filter_candidates(rows, PlaylistConstraints())
    assert len(free.selected) == 3 and free.total_known_seconds == 0
    assert free.known_durations_only and "runtime_covers_known_durations_only" in free.warnings
    strict = filter_candidates(rows, PlaylistConstraints(language="EN-gb"))
    assert len(strict.selected) == 1 and strict.selected[0].duration_seconds is None
    assert dict(strict.excluded)["SYNV_000002"] == "language_mismatch"


def test_canonical_duplicate_ties_item_limit_and_frozen_contract():
    first = candidate(1)
    duplicate = replace(first, video_id="https://youtu.be/SYNV_000001")
    result = filter_candidates(
        [candidate(3), duplicate, first, candidate(2)], PlaylistConstraints(max_items=2)
    )
    assert [item.video_id for item in result.selected] == ["SYNV_000001", "SYNV_000002"]
    assert result.excluded == (("SYNV_000001", "duplicate"), ("SYNV_000003", "item_limit_reached"))
    with pytest.raises(FrozenInstanceError):
        first.title = "changed"


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_items", 0),
        ("max_items", 11),
        ("max_items", True),
        ("max_total_seconds", 0),
        ("max_video_seconds", -1),
        ("max_video_seconds", True),
        ("language", "en_US"),
        ("language", ""),
        ("language", "und"),
        ("privacy", "secret"),
    ],
)
def test_invalid_constraints_fail_before_candidate_iteration(field, value):
    class Unreadable:
        def __iter__(self):
            raise AssertionError("Candidate iteration must not start")

    with pytest.raises(ConstraintViolationError):
        filter_candidates(Unreadable(), replace(PlaylistConstraints(), **{field: value}))


def test_configured_item_cap_and_empty_warning():
    result = filter_candidates([], PlaylistConstraints(max_items=20), max_playlist_items=20)
    assert result.warnings == ("fewer_than_requested", "all_excluded")
    with pytest.raises(ConstraintViolationError):
        filter_candidates([], PlaylistConstraints(), max_playlist_items=21)


@pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf"), True])
def test_nonfinite_or_boolean_relevance_cannot_enter_ordering(score):
    with pytest.raises(ConstraintViolationError):
        filter_candidates([candidate(1, relevance=score)], PlaylistConstraints())
