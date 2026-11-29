import random

from yt_intel.playlists import PlaylistCandidate, PlaylistConstraints, filter_candidates


def test_seeded_selection_invariants_and_determinism():
    rng = random.Random(21680)  # noqa: S311 -- reproducible synthetic QA, not security
    for _ in range(200):
        rows = [
            PlaylistCandidate(
                f"SYNV_{index:06}",
                "synthetic",
                "synthetic",
                rng.choice([None, 0, 599, 600, 1200, 1201, 3600]),
                rng.choice([None, "und", "en", "en-US", "fr"]),
                rng.random(),
            )
            for index in range(40)
        ]
        rng.shuffle(rows)
        limits = PlaylistConstraints(
            max_total_seconds=7200,
            max_video_seconds=1200,
            language="en",
            max_items=rng.randint(1, 10),
        )
        result = filter_candidates(rows, limits)
        assert result == filter_candidates(rows, limits)
        selected = result.selected
        ids = [item.video_id for item in selected]
        assert len(ids) == len(set(ids)) and len(ids) <= limits.max_items
        assert set(ids).isdisjoint(item[0] for item in result.excluded)
        assert result.total_known_seconds == sum(item.duration_seconds for item in selected)
        assert result.total_known_seconds <= 7200
        assert all(
            item.duration_seconds is not None and item.duration_seconds <= 1200 for item in selected
        )
        assert all(item.language.lower().split("-")[0] == "en" for item in selected)
        assert list(selected) == sorted(selected, key=lambda item: (-item.relevance, item.video_id))
