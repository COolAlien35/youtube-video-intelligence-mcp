"""Unit tests for FixtureProvider, FixtureWritePlaylistProvider, and FixtureAccountProvider."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.provider.account_fixture import FixtureAccountProvider
from yt_intel.provider.models import AccountRef
from yt_intel.provider.write import Fault
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider

if TYPE_CHECKING:
    from yt_intel.provider.fixture import FixtureProvider

pytestmark = pytest.mark.unit


async def test_fixture_provider_validation_and_missing_entity_edges(
    fixture_provider: FixtureProvider,
) -> None:
    unknown = AccountRef("unknown_fixture_owner")
    with pytest.raises(AppError) as owner_err:
        await fixture_provider.list_liked_videos(unknown, limit=5)
    assert owner_err.value.code is ErrorCode.AUTH_REQUIRED

    known_key = next(iter(fixture_provider.playlists))
    known = AccountRef(known_key)

    with pytest.raises(AppError) as ch_err:
        await fixture_provider.get_channels([f"UC{i}" for i in range(51)])
    assert ch_err.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(AppError) as sc_max:
        await fixture_provider.search_channels("python", max_results=51)
    assert sc_max.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(AppError) as sc_tok:
        await fixture_provider.search_channels("python", page_token="BAD_CURSOR")  # noqa: S106
    assert sc_tok.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(AppError) as sv_max:
        await fixture_provider.search_videos("python", max_results=-1)
    assert sv_max.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(AppError) as sv_tok:
        await fixture_provider.search_videos("python", page_token="BAD_CURSOR")  # noqa: S106
    assert sv_tok.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(AppError) as likes_neg:
        await fixture_provider.list_liked_videos(known, limit=-1)
    assert likes_neg.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(AppError) as bad_vis:
        await fixture_provider.create_playlist(known, "My List", "desc", "friends")
    assert bad_vis.value.code is ErrorCode.INVALID_INPUT

    pid = await fixture_provider.create_playlist(known, "My List", "desc", "private")
    with pytest.raises(AppError) as missing_vid:
        await fixture_provider.insert_playlist_item(known, pid, "NO_SUCH_VIDEO")
    assert missing_vid.value.code is ErrorCode.NOT_FOUND_OR_UNAVAILABLE


async def test_write_and_account_fixture_provider_remaining_branches() -> None:
    principal = Principal("https://issuer.example", "alice")
    writer = FixtureWritePlaylistProvider(
        faults=[
            Fault(op="find_playlists", at=1, kind="timeout_after_success"),
            Fault(op="list_playlist_items", at=1, kind="timeout_before_effect"),  # type: ignore[arg-type]
        ]
    )
    with pytest.raises(AppError) as find_err:
        await writer.find_playlists(principal, title="X", created_after=datetime.now(UTC))
    assert find_err.value.code is ErrorCode.UPSTREAM_ERROR
    assert find_err.value.retryable is True

    with pytest.raises(AppError) as items_err:
        await writer.list_playlist_items(principal, "PL123")
    assert items_err.value.code is ErrorCode.UPSTREAM_ERROR

    acc = FixtureAccountProvider(
        {principal.key: "s1"},
        raw_sets={"s1": {"likes": {"items": None}}},
    )
    with pytest.raises(AppError) as non_list_err:
        await acc.list_liked_videos(principal)
    assert non_list_err.value.code is ErrorCode.UPSTREAM_ERROR
