"""Edge-case unit tests for build_interest_profile with empty or unusable signals."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from yt_intel.provider.account_models import PlaylistSummary
from yt_intel.provider.models import Subscription
from yt_intel.services.profile import build_interest_profile

pytestmark = pytest.mark.unit


def test_build_interest_profile_handles_empty_and_unusable_signals() -> None:
    subs = [
        Subscription(channel_id="UC_1", subscription_created_at=datetime(2026, 1, 1, tzinfo=UTC)),
    ]
    playlists = [
        PlaylistSummary(playlist_id="PL_1", title=None, item_count=0),
    ]
    profile = build_interest_profile(liked_videos=(), subscriptions=subs, playlists=playlists)
    assert profile.usable is False
    assert profile.signals_used == {"liked_videos": 0, "subscriptions": 0, "playlists": 0}
    assert profile.unusable_ignored["subscriptions"] == 1
    assert profile.unusable_ignored["playlists"] == 1
    assert profile.term_counts == {}
