"""Live YouTube Data API v3 write provider - gated behind policy flags (Phase 6).

This module is intentionally kept as a stub. Real API calls are blocked until
all required policy gates (POL-04, POL-05, POL-08) are opened in writing AND
``live_youtube_enabled=True`` and ``playlist_writes_enabled=True`` are set in
:class:`~yt_intel.config.settings.Settings`.

Instantiating this class when any gate is closed raises
:class:`~yt_intel.common.errors.PolicyGateClosedError` immediately so the
executor can fail-fast before touching any network.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from yt_intel.common.errors import PolicyGateClosedError

if TYPE_CHECKING:
    from datetime import datetime

    from yt_intel.common.types import Principal
    from yt_intel.config.settings import Settings
    from yt_intel.provider.write import (
        ChannelInfo,
        CreatedItem,
        CreatedPlaylist,
        PlaylistSummaryInfo,
        RemotePlaylistItem,
    )
    from yt_intel.security.token_source import TokenSource

logger = logging.getLogger(__name__)


class LivePlaylistWriteProvider:
    """Real YouTube Data API v3 write provider.

    **Currently a stub.** All methods raise :class:`NotImplementedError` until
    the write-path feature gates are opened and the implementation is added.

    Policy gates required (all must be ``True``):
        - ``settings.pol_04_open``
        - ``settings.pol_05_open``
        - ``settings.pol_08_open``
        - ``settings.live_youtube_enabled``
        - ``settings.playlist_writes_enabled``
    """

    def __init__(self, token_source: TokenSource, settings: Settings) -> None:
        if not (
            settings.pol_04_open
            and settings.pol_05_open
            and settings.pol_08_open
            and settings.live_youtube_enabled
            and settings.playlist_writes_enabled
        ):
            raise PolicyGateClosedError()

        self._token_source = token_source
        self._settings = settings

    async def get_my_channel(self, principal: Principal) -> ChannelInfo:
        raise NotImplementedError("Live write provider is not yet implemented.")

    async def create_playlist(
        self,
        principal: Principal,
        *,
        title: str,
        description: str,
        privacy: str,
    ) -> CreatedPlaylist:
        raise NotImplementedError("Live write provider is not yet implemented.")

    async def insert_playlist_item(
        self,
        principal: Principal,
        *,
        playlist_id: str,
        video_id: str,
        position: int,
    ) -> CreatedItem:
        raise NotImplementedError("Live write provider is not yet implemented.")

    async def find_playlists(
        self,
        principal: Principal,
        *,
        title: str,
        created_after: datetime,
    ) -> tuple[PlaylistSummaryInfo, ...]:
        raise NotImplementedError("Live write provider is not yet implemented.")

    async def list_playlist_items(
        self,
        principal: Principal,
        playlist_id: str,
    ) -> tuple[RemotePlaylistItem, ...]:
        raise NotImplementedError("Live write provider is not yet implemented.")
