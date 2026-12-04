"""Unit tests for LivePlaylistWriteProvider fail-closed method stubs when gates are open."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from yt_intel.common import Principal
from yt_intel.provider.write_live import LivePlaylistWriteProvider

pytestmark = [pytest.mark.unit, pytest.mark.security]


class _StubTokenSource:
    def access_token(self, principal: Principal, *, required_scopes: Any = ()) -> str:
        return "FAKE_write_token"


async def test_live_write_provider_raises_not_implemented_on_each_write_method() -> None:
    open_stub = SimpleNamespace(
        live_youtube_enabled=True,
        playlist_writes_enabled=True,
        **{f"pol_0{i}_open": True for i in range(1, 9)},
        **{f"pol_0{i}_evidence": f"POL-10{i}" for i in range(1, 9)},
    )
    provider = LivePlaylistWriteProvider(
        _StubTokenSource(),  # type: ignore[arg-type]
        open_stub,  # type: ignore[arg-type]
    )
    principal = Principal("https://issuer.example", "alice")

    with pytest.raises(NotImplementedError):
        await provider.get_my_channel(principal)
    with pytest.raises(NotImplementedError):
        await provider.create_playlist(principal, title="X", description="Y", privacy="private")
    with pytest.raises(NotImplementedError):
        await provider.insert_playlist_item(
            principal, playlist_id="PL1", video_id="VID1", position=0
        )
    with pytest.raises(NotImplementedError):
        await provider.find_playlists(principal, title="X", created_after=datetime.now(UTC))
    with pytest.raises(NotImplementedError):
        await provider.list_playlist_items(principal, "PL1")
