import json

import pytest

from yt_intel.provider.account import (
    parse_liked_videos_response,
    parse_playlist_items_response,
    parse_playlists_response,
    parse_subscriptions_response,
)


@pytest.mark.parametrize(
    "filename,parser,count",
    [
        ("liked_videos_basic", parse_liked_videos_response, 8),
        ("liked_videos_empty", parse_liked_videos_response, 0),
        ("liked_videos_duplicates", parse_liked_videos_response, 2),
        ("subscriptions_basic", parse_subscriptions_response, 2),
        ("subscriptions_empty", parse_subscriptions_response, 0),
        ("playlists_basic", parse_playlists_response, 1),
        ("playlist_items_basic", parse_playlist_items_response, 3),
        ("video_details_for_playlist_items", parse_liked_videos_response, 3),
        ("account_unusable_signals", parse_liked_videos_response, 8),
    ],
)
def test_raw_valid_cases_use_the_real_parsers(fixtures_dir, filename, parser, count):
    path = fixtures_dir.parent / "account" / f"{filename}.json"
    assert len(parser(json.loads(path.read_text())).items) == count


def test_invalid_fields_preserve_unknown_and_missing(fixtures_dir):
    root = fixtures_dir.parent / "account"
    raw = json.loads((root / "liked_videos_invalid_fields.json").read_text())
    first = parse_liked_videos_response(raw).items[0]
    assert first.title is None and first.tags is None
    assert first.duration_seconds is None and first.video_published_at is None
    assert {"duration_seconds", "video_published_at"} <= set(first.invalid_fields)
    items = json.loads((root / "playlist_items_invalid_timestamps.json").read_text())
    item = parse_playlist_items_response(items).items[0]
    assert item.playlist_item_added_at is None
    assert "playlist_item_added_at" in item.invalid_fields


async def test_two_principals_get_distinct_marker_sets(
    account_provider_two_principals, principal_a, principal_b
):
    provider = account_provider_two_principals
    a = await provider.list_liked_videos(principal_a)
    b = await provider.list_liked_videos(principal_b)
    assert all(item.title.startswith("A-ONLY") for item in a.items)
    assert all(item.title.startswith("B-ONLY") for item in b.items)
    assert {item.video_id for item in a.items}.isdisjoint(item.video_id for item in b.items)
    assert (
        a.items[1].video_published_at
        == a.items[2].video_published_at
        == a.items[3].video_published_at
    )
