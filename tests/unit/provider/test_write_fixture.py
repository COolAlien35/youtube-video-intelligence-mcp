"""Unit tests for FixtureWritePlaylistProvider (Phase 6)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.common.types import Principal
from yt_intel.provider.write import ChannelRequiredError, Fault
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.security.token_source import ReauthorizationRequiredError

_P = Principal(issuer="test", subject="user1")
_P2 = Principal(issuer="test", subject="user2")


async def test_fixture_provider_happy_path_create_and_insert() -> None:
    provider = FixtureWritePlaylistProvider()

    channel = await provider.get_my_channel(_P)
    assert channel.channel_id.startswith("UC_")
    assert "user1" in channel.title

    playlist = await provider.create_playlist(
        _P, title="My Playlist", description="desc", privacy="private"
    )
    assert playlist.playlist_id.startswith("PL_")
    assert playlist.title == "My Playlist"
    assert playlist.privacy == "private"
    assert isinstance(playlist.created_at, datetime)

    item = await provider.insert_playlist_item(
        _P, playlist_id=playlist.playlist_id, video_id="dQw4w9WgXcQ", position=0
    )
    assert item.playlist_item_id.startswith("PLI_")
    assert item.playlist_id == playlist.playlist_id
    assert item.video_id == "dQw4w9WgXcQ"
    assert item.position == 0

    # list items
    items = await provider.list_playlist_items(_P, playlist.playlist_id)
    assert len(items) == 1
    assert items[0].video_id == "dQw4w9WgXcQ"

    # call counters
    assert provider.calls["get_my_channel"] == 1
    assert provider.calls["create_playlist"] == 1
    assert provider.calls["insert_playlist_item"] == 1
    assert provider.calls["list_playlist_items"] == 1


async def test_fixture_provider_fault_timeout_before_effect_no_side_effect() -> None:
    """timeout_before_effect must NOT create the playlist."""
    provider = FixtureWritePlaylistProvider(
        faults=[Fault(op="create_playlist", at=1, kind="timeout_before_effect")]
    )
    with pytest.raises(AppError) as exc_info:
        await provider.create_playlist(
            _P, title="T", description="d", privacy="private"
        )
    assert exc_info.value.code == ErrorCode.UPSTREAM_ERROR

    # No playlist should have been stored
    playlists = await provider.find_playlists(
        _P, title="T", created_after=datetime(2000, 1, 1, tzinfo=UTC)
    )
    assert len(playlists) == 0


async def test_fixture_provider_fault_timeout_after_success_has_side_effect() -> None:
    """timeout_after_success must store the playlist BEFORE raising."""
    provider = FixtureWritePlaylistProvider(
        faults=[Fault(op="create_playlist", at=1, kind="timeout_after_success")]
    )
    with pytest.raises(AppError) as exc_info:
        await provider.create_playlist(
            _P, title="Hidden", description="d", privacy="private"
        )
    assert exc_info.value.code == ErrorCode.UPSTREAM_ERROR

    # Playlist WAS stored (timeout_after_success)
    playlists = await provider.find_playlists(
        _P, title="Hidden", created_after=datetime(2000, 1, 1, tzinfo=UTC)
    )
    assert len(playlists) == 1
    assert playlists[0].title == "Hidden"


async def test_fixture_provider_find_playlists_by_title_and_date() -> None:
    provider = FixtureWritePlaylistProvider()

    before = datetime.now(UTC)
    pl1 = await provider.create_playlist(
        _P, title="Alpha", description="d", privacy="private"
    )
    _ = await provider.create_playlist(
        _P, title="Beta", description="d", privacy="private"
    )

    # Only title match
    results = await provider.find_playlists(_P, title="Alpha", created_after=before)
    assert len(results) == 1
    assert results[0].playlist_id == pl1.playlist_id

    # No results for different principal
    results2 = await provider.find_playlists(_P2, title="Alpha", created_after=before)
    assert len(results2) == 0


async def test_fixture_provider_signup_required_fault() -> None:
    provider = FixtureWritePlaylistProvider(
        faults=[Fault(op="get_my_channel", at=0, kind="signup_required")]
    )
    with pytest.raises(ChannelRequiredError):
        await provider.get_my_channel(_P)


async def test_fixture_provider_quota_exceeded_fault() -> None:
    provider = FixtureWritePlaylistProvider(
        faults=[Fault(op="insert_playlist_item", at=1, kind="quota_exceeded")]
    )
    with pytest.raises(AppError) as exc_info:
        await provider.insert_playlist_item(
            _P, playlist_id="PL_x", video_id="vid1", position=0
        )
    assert exc_info.value.code == ErrorCode.QUOTA_EXCEEDED


async def test_fixture_provider_invalid_grant_fault() -> None:
    provider = FixtureWritePlaylistProvider(
        faults=[Fault(op="create_playlist", at=1, kind="invalid_grant")]
    )
    with pytest.raises(ReauthorizationRequiredError):
        await provider.create_playlist(
            _P, title="T", description="d", privacy="private"
        )


async def test_fixture_provider_fault_fires_only_on_matching_call() -> None:
    """Fault at=2 should let call 1 succeed and fault call 2."""
    provider = FixtureWritePlaylistProvider(
        faults=[Fault(op="insert_playlist_item", at=2, kind="permanent_error")]
    )
    # First insert succeeds
    item = await provider.insert_playlist_item(
        _P, playlist_id="PL_x", video_id="v1", position=0
    )
    assert item.video_id == "v1"
    # Second insert faults
    with pytest.raises(AppError) as exc_info:
        await provider.insert_playlist_item(
            _P, playlist_id="PL_x", video_id="v2", position=1
        )
    assert exc_info.value.code == ErrorCode.UPSTREAM_ERROR


async def test_fixture_provider_principals_isolated() -> None:
    """Items stored for one principal must not appear for another."""
    provider = FixtureWritePlaylistProvider()
    pl = await provider.create_playlist(
        _P, title="shared", description="", privacy="private"
    )
    await provider.insert_playlist_item(
        _P, playlist_id=pl.playlist_id, video_id="v1", position=0
    )
    # Same playlist_id, different principal
    items = await provider.list_playlist_items(_P2, pl.playlist_id)
    assert len(items) == 0
