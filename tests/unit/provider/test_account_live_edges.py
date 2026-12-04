"""Unit tests for LiveAccountProvider endpoints with MockTransport and parser error branches."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.provider.account import (
    parse_playlist_items_response,
    parse_playlists_response,
    parse_subscriptions_response,
)
from yt_intel.provider.account_live import LiveAccountProvider

pytestmark = [pytest.mark.unit, pytest.mark.security]


class _FakeTokenSource:
    def access_token(self, principal: Principal, *, required_scopes: Any = ()) -> str:
        return "FAKE_access_token"


def _open_settings_stub() -> Any:
    return SimpleNamespace(
        live_youtube_enabled=True,
        pol_04_open=True,
        pol_04_evidence="POL-104",
        pol_05_open=True,
        pol_05_evidence="POL-105",
        pol_07_open=True,
        pol_07_evidence="POL-107",
        pol_08_open=True,
        pol_08_evidence="POL-108",
    )


async def test_live_account_provider_endpoints_pagination_and_error_body_fallback() -> None:
    seen_params: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = dict(request.url.params)
        seen_params.append((path, params))
        if params.get("pageToken") == "BAD_TEXT":
            return httpx.Response(502, content=b"not-json")
        if path.endswith("/videos"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "dQw4w9WgXcQ",
                            "snippet": {
                                "title": "Song",
                                "channelId": "UC0000000000000000000001",
                                "publishedAt": "2026-01-01T00:00:00Z",
                            },
                            "contentDetails": {"duration": "PT3M33S"},
                        }
                    ],
                    "nextPageToken": "NEXT1",
                },
            )
        if path.endswith("/subscriptions"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "SUB1",
                            "snippet": {
                                "title": "Chan",
                                "publishedAt": "2026-01-01T00:00:00Z",
                                "resourceId": {"channelId": "UC0000000000000000000001"},
                            },
                        }
                    ]
                },
            )
        if path.endswith("/playlists"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "PL00000000000000001",
                            "snippet": {"title": "My List"},
                            "contentDetails": {"itemCount": 2},
                        }
                    ]
                },
            )
        if path.endswith("/playlistItems"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "PLI1",
                            "snippet": {
                                "position": 0,
                                "publishedAt": "2026-01-01T00:00:00Z",
                                "resourceId": {"videoId": "dQw4w9WgXcQ"},
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404)

    principal = Principal("https://issuer.example", "alice")

    # Default http_client construction works without issuing network calls
    default_provider = LiveAccountProvider(_open_settings_stub(), _FakeTokenSource())
    await default_provider._client.aclose()

    async with httpx.AsyncClient(
        base_url="https://www.googleapis.com/youtube/v3",
        transport=httpx.MockTransport(handler),
    ) as client:
        provider = LiveAccountProvider(
            _open_settings_stub(),
            _FakeTokenSource(),
            http_client=client,
        )
        likes = await provider.list_liked_videos(principal, page_token="P1", page_size=10)  # noqa: S106
        subs = await provider.list_subscriptions(principal, page_token="P2", page_size=15)  # noqa: S106
        pls = await provider.list_playlists(principal, page_token="P3", page_size=20)  # noqa: S106
        items = await provider.list_playlist_items(
            principal,
            "PL00000000000000001",
            page_token="P4",  # noqa: S106
            page_size=25,
        )

        with pytest.raises(AppError) as non_json_err:
            await provider.list_liked_videos(principal, page_token="BAD_TEXT")  # noqa: S106
        assert non_json_err.value.code is ErrorCode.UPSTREAM_ERROR

    assert likes.items[0].video_id == "dQw4w9WgXcQ"
    assert likes.next_page_token == "NEXT1"  # noqa: S105
    assert subs.items[0].channel_id == "UC0000000000000000000001"
    assert pls.items[0].item_count == 2
    assert items.items[0].video_id == "dQw4w9WgXcQ"
    assert [p for _, p in seen_params[:4]] == [
        {
            "part": "snippet,contentDetails",
            "myRating": "like",
            "maxResults": "10",
            "pageToken": "P1",
        },
        {"part": "snippet", "mine": "true", "maxResults": "15", "pageToken": "P2"},
        {"part": "snippet,contentDetails", "mine": "true", "maxResults": "20", "pageToken": "P3"},
        {
            "part": "snippet",
            "playlistId": "PL00000000000000001",
            "maxResults": "25",
            "pageToken": "P4",
        },
    ]


def test_account_parsers_reject_malformed_shapes() -> None:
    with pytest.raises(AppError) as sub_no_snip:
        parse_subscriptions_response({"items": [{"id": "s1"}]})
    assert sub_no_snip.value.code is ErrorCode.UPSTREAM_ERROR

    with pytest.raises(AppError) as sub_no_res:
        parse_subscriptions_response({"items": [{"id": "s1", "snippet": {}}]})
    assert sub_no_res.value.code is ErrorCode.UPSTREAM_ERROR

    pls = parse_playlists_response(
        {"items": [{"id": "PL1234567890", "snippet": "bad", "contentDetails": "bad"}]}
    )
    assert pls.items[0].title is None
    assert pls.items[0].item_count is None

    with pytest.raises(AppError) as pli_no_snip:
        parse_playlist_items_response({"items": [{"id": "i1"}]})
    assert pli_no_snip.value.code is ErrorCode.UPSTREAM_ERROR

    with pytest.raises(AppError) as pli_no_res:
        parse_playlist_items_response({"items": [{"id": "i1", "snippet": {}}]})
    assert pli_no_res.value.code is ErrorCode.UPSTREAM_ERROR
