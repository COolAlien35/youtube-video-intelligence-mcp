"""Edge-case tests for FixtureAccountProvider pagination, faults, and error mapping."""

from __future__ import annotations

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.provider.account_fixture import FixtureAccountProvider
from yt_intel.provider.fixture import FaultPlan

pytestmark = pytest.mark.unit


async def test_fixture_account_provider_rejects_unmapped_and_missing_resources() -> None:
    principal = Principal("https://issuer.example", "alice")
    unknown = Principal("https://issuer.example", "nobody")
    provider = FixtureAccountProvider({principal.key: "set_a"}, raw_sets={"set_a": {}})

    with pytest.raises(AppError) as auth_exc:
        await provider.list_liked_videos(unknown)
    assert auth_exc.value.code == ErrorCode.AUTH_REQUIRED

    with pytest.raises(AppError) as missing_exc:
        await provider.list_liked_videos(principal)
    assert missing_exc.value.code == ErrorCode.NOT_FOUND_OR_UNAVAILABLE


async def test_fixture_account_provider_pagination_and_playlist_endpoints() -> None:
    principal = Principal("https://issuer.example", "alice")
    raw_sets = {
        "set_a": {
            "playlists": {
                "items": [
                    {
                        "id": "PL_1",
                        "snippet": {"title": "First"},
                        "contentDetails": {"itemCount": 1},
                    },
                    {
                        "id": "PL_2",
                        "snippet": {"title": "Second"},
                        "contentDetails": {"itemCount": 0},
                    },
                ],
                "pageInfo": {"totalResults": 2},
            },
            "PL_1": {
                "items": [
                    {
                        "id": "pi_1",
                        "snippet": {
                            "publishedAt": "2026-10-01T10:00:00Z",
                            "resourceId": {"videoId": "SYNV_000001"},
                        },
                    }
                ]
            },
        }
    }
    provider = FixtureAccountProvider({principal.key: "set_a"}, raw_sets=raw_sets)

    p1 = await provider.list_playlists(principal, page_size=1)
    assert len(p1.items) == 1
    assert p1.next_page_token is not None
    assert p1.next_page_token.endswith(":1")
    p2 = await provider.list_playlists(principal, page_token=p1.next_page_token, page_size=1)
    assert len(p2.items) == 1
    assert p2.next_page_token is None

    items = await provider.list_playlist_items(principal, "PL_1")
    assert len(items.items) == 1
    assert items.items[0].video_id == "SYNV_000001"

    with pytest.raises(AppError) as size_exc:
        await provider.list_playlists(principal, page_size=0)
    assert size_exc.value.code == ErrorCode.INVALID_INPUT

    for bad_token in ("bad", "offset:abc", "offset:-1", "offset:99"):
        with pytest.raises(AppError) as tok_exc:
            await provider.list_playlists(principal, page_token=bad_token)
        assert tok_exc.value.code == ErrorCode.INVALID_INPUT


async def test_fixture_account_provider_fault_injection() -> None:
    principal = Principal("https://issuer.example", "alice")
    provider = FixtureAccountProvider(
        {principal.key: "set_a"},
        raw_sets={"set_a": {"playlists": {"items": []}}},
        faults=FaultPlan(method="list_playlists", nth=1, status=429, reason="quotaExceeded"),
    )
    with pytest.raises(AppError) as exc_info:
        await provider.list_playlists(principal)
    assert exc_info.value.code == ErrorCode.QUOTA_EXCEEDED
