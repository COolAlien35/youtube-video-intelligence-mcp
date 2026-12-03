"""Edge-case unit tests for EngagementRequest validation."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from yt_intel.analytics.engine import Window
from yt_intel.services.engagement import EngagementRequest

pytestmark = pytest.mark.unit


def test_engagement_request_validates_playlist_id_and_default_compare_bounds() -> None:
    win = Window(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC))

    # playlist_items requires playlist_id
    with pytest.raises(ValidationError, match="playlist ID"):
        EngagementRequest(source="playlist_items", period=win, playlist_id=None)

    # Non-playlist source rejects playlist_id
    with pytest.raises(ValidationError, match="playlist ID"):
        EngagementRequest(source="liked_videos", period=win, playlist_id="PL_1")

    # OverflowError when default compare window precedes datetime.min
    overflow_win = Window(datetime(1, 1, 2, tzinfo=UTC), datetime(10, 1, 1, tzinfo=UTC))
    with pytest.raises(ValidationError, match="date range"):
        EngagementRequest(source="liked_videos", period=overflow_win)
