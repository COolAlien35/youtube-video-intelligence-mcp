"""Edge-case unit tests for account response parsers in yt_intel.provider.account."""

from __future__ import annotations

import pytest

from yt_intel.common import AppError, ErrorCode
from yt_intel.provider.account import (
    parse_liked_videos_response,
    parse_playlist_items_response,
    parse_playlists_response,
    parse_subscriptions_response,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "payload",
    [
        "not-a-dict",
        {},
        {"items": ["not-a-dict"]},
    ],
)
def test_account_parsers_reject_non_object_shapes(payload: object) -> None:
    with pytest.raises(AppError) as exc_info:
        parse_liked_videos_response(payload)  # type: ignore[arg-type]
    assert exc_info.value.code == ErrorCode.UPSTREAM_ERROR


def test_account_parsers_validate_ids_and_record_invalid_optional_fields() -> None:
    with pytest.raises(AppError) as bad_vid:
        parse_liked_videos_response(
            {
                "items": [
                    {
                        "id": "bad!",
                        "snippet": {"channelId": "UC1234567890123456789012"},
                    }
                ]
            }
        )
    assert bad_vid.value.code == ErrorCode.UPSTREAM_ERROR

    with pytest.raises(AppError) as bad_chan:
        parse_liked_videos_response(
            {
                "items": [
                    {
                        "id": "SYNV_000001",
                        "snippet": {"channelId": "bad-channel"},
                    }
                ]
            }
        )
    assert bad_chan.value.code == ErrorCode.UPSTREAM_ERROR

    parsed = parse_liked_videos_response(
        {
            "items": [
                {
                    "id": "SYNV_000001",
                    "snippet": {
                        "channelId": "UC1234567890123456789012",
                        "title": 123,
                        "publishedAt": 456,
                        "tags": "not-a-list",
                    },
                    "contentDetails": {"duration": 999},
                }
            ]
        }
    )
    item = parsed.items[0]
    assert item.title is None
    assert item.video_published_at is None
    assert item.tags is None
    assert item.duration_seconds is None
    assert {"title", "video_published_at", "tags", "duration_seconds"}.issubset(
        set(item.invalid_fields)
    )


def test_subscription_playlist_and_item_parsers_handle_bad_ids_and_optional_types() -> None:
    with pytest.raises(AppError) as bad_sub:
        parse_subscriptions_response({"items": [{"id": "s1", "snippet": {"resourceId": "bad"}}]})
    assert bad_sub.value.code == ErrorCode.UPSTREAM_ERROR

    with pytest.raises(AppError) as bad_pl:
        parse_playlists_response({"items": [{"id": "bad!"}]})
    assert bad_pl.value.code == ErrorCode.UPSTREAM_ERROR

    pl_page = parse_playlists_response(
        {
            "items": [
                {
                    "id": "PL_valid_01",
                    "snippet": {"title": 99},
                    "contentDetails": {"itemCount": True},
                }
            ]
        }
    )
    assert pl_page.items[0].item_count is None
    assert "item_count" in pl_page.items[0].invalid_fields

    with pytest.raises(AppError) as bad_pi:
        parse_playlist_items_response({"items": [{"id": "pi1", "snippet": "bad"}]})
    assert bad_pi.value.code == ErrorCode.UPSTREAM_ERROR
