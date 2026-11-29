"""Unit tests for the pure FR-3 interest profile builder."""

from datetime import UTC, datetime

from yt_intel.provider.account_models import PlaylistSummary
from yt_intel.provider.models import Subscription, VideoMetadata
from yt_intel.services.profile import build_interest_profile


def _video(
    vid: str,
    title: str,
    *,
    tags: tuple[str, ...] = (),
    category_id: str | None = "28",
) -> VideoMetadata:
    return VideoMetadata(
        id=vid,
        title=title,
        description="ignored raw description",
        channel_id="UC_chan_1",
        channel_title="Test Channel",
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        tags=tags,
        category_id=category_id,
        duration_seconds=300,
        default_audio_language="en",
        view_count=100,
    )


def test_profile_deduplicates_canonical_ids_and_ignores_unusable() -> None:
    liked = [
        _video("v1", "Optics Lab", tags=("optics",)),
        _video("v1", "Optics Lab", tags=("optics",)),  # duplicate ID
        _video("v2", "", tags=()),  # unusable: no title or tags
    ]
    subs = [
        Subscription(channel_id="UC_1", subscription_created_at=datetime(2026, 1, 1, tzinfo=UTC)),
        Subscription(channel_id="UC_1", subscription_created_at=datetime(2026, 1, 1, tzinfo=UTC)),
    ]
    playlists = [
        PlaylistSummary(playlist_id="PL_1", title="Quantum Notes", item_count=3),
        PlaylistSummary(playlist_id="PL_1", title="Quantum Notes", item_count=3),
        PlaylistSummary(playlist_id="PL_2", title="", item_count=0),
    ]

    profile = build_interest_profile(liked, subs, playlists)
    assert profile.usable is True
    assert profile.duplicates_collapsed == {
        "liked_videos": 1,
        "subscriptions": 1,
        "playlists": 1,
    }
    assert profile.signals_used == {
        "liked_videos": 1,
        "subscriptions": 0,
        "playlists": 1,
    }
    assert profile.unusable_ignored == {
        "liked_videos": 1,
        "subscriptions": 1,
        "playlists": 1,
    }
    assert profile.liked_ids == frozenset({"v1", "v2"})
    assert "optics" in profile.seed_document.title
    assert "quantum" in profile.seed_document.description
    assert profile.term_sources["optics"] == ("liked_videos",)
    assert profile.term_sources["quantum"] == ("playlists",)


def test_profile_empty_or_unusable_is_not_usable() -> None:
    profile = build_interest_profile([_video("v1", "", tags=())])
    assert profile.usable is False
    assert profile.query == ""
    assert profile.signals_used["liked_videos"] == 0
    assert profile.unusable_ignored["liked_videos"] == 1
