"""Unit tests for AccountSignalsLoader pagination, cap truncation, and partial failures."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from yt_intel.account.loader import AccountSignalsLoader
from yt_intel.account.types import SignalKind
from yt_intel.cache.store import CacheStore
from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.common.types import Principal
from yt_intel.config.settings import Settings
from yt_intel.provider.account import Page
from yt_intel.provider.account_models import (
    LikedVideo,
    PlaylistItem,
    PlaylistSummary,
    Subscription,
)
from yt_intel.quota.limits import PrincipalLimiter
from yt_intel.quota.preflight import QuotaPlanner
from yt_intel.quota.service import QuotaService
from yt_intel.storage import ScopedSession, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


class _PagingTestProvider:
    def __init__(
        self, *, fail_on_first_page: bool = False, fail_on_second_page: bool = False
    ) -> None:
        self.fail_on_first_page = fail_on_first_page
        self.fail_on_second_page = fail_on_second_page

    async def list_liked_videos(
        self,
        principal: Principal,
        *,
        page_token: str | None = None,
        page_size: int = 50,
    ) -> Page[LikedVideo]:
        if self.fail_on_first_page and page_token is None:
            raise AppError(ErrorCode.UPSTREAM_ERROR, "page 1 down")
        if self.fail_on_second_page and page_token == "p2":  # noqa: S105
            raise AppError(ErrorCode.UPSTREAM_ERROR, "page 2 down")
        idx = 0 if page_token is None else 1
        vid = f"VID_{idx:08d}"
        return Page(
            items=(
                LikedVideo(
                    video_id=vid,
                    title=f"Title {idx}",
                    description=None,
                    tags=None,
                    category_id=None,
                    channel_id="UC0000000000000000000001",
                    channel_title="Chan",
                    duration_seconds=60,
                    video_published_at=datetime(2026, 1, 1, tzinfo=UTC),
                ),
            ),
            next_page_token="p2" if page_token is None else None,
            reported_total=2,
        )

    async def list_subscriptions(
        self,
        principal: Principal,
        *,
        page_token: str | None = None,
        page_size: int = 50,
    ) -> Page[Subscription]:
        if self.fail_on_second_page and page_token == "s2":  # noqa: S105
            raise AppError(ErrorCode.UPSTREAM_ERROR, "sub page 2 down")
        idx = 0 if page_token is None else 1
        return Page(
            items=(
                Subscription(
                    subscription_id=f"sub_{idx}",
                    channel_id=f"UC000000000000000000000{idx}",
                    channel_title=f"Channel {idx}",
                    subscription_created_at=datetime(2026, 1, 1, tzinfo=UTC),
                ),
            ),
            next_page_token="s2" if page_token is None else None,
            reported_total=2,
        )

    async def list_playlists(
        self,
        principal: Principal,
        *,
        page_token: str | None = None,
        page_size: int = 50,
    ) -> Page[PlaylistSummary]:
        return Page(
            items=(PlaylistSummary(playlist_id="PL0000000000000001", title="P1", item_count=2),),
            next_page_token=None,
            reported_total=1,
        )

    async def list_playlist_items(
        self,
        principal: Principal,
        playlist_id: str,
        *,
        page_token: str | None = None,
        page_size: int = 50,
    ) -> Page[PlaylistItem]:
        if self.fail_on_second_page and page_token == "i2":  # noqa: S105
            raise AppError(ErrorCode.UPSTREAM_ERROR, "items page 2 down")
        idx = 0 if page_token is None else 1
        return Page(
            items=(
                PlaylistItem(
                    playlist_item_id=f"item_{idx}",
                    video_id=f"VID_{idx:08d}",
                    position=idx,
                    playlist_item_added_at=datetime(2026, 1, 1, tzinfo=UTC),
                ),
            ),
            next_page_token="i2" if page_token is None else None,
            reported_total=2,
        )


async def test_loader_pagination_cap_and_midstream_interruption(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "loader_page",
        account_subscription_cap=1,
        account_playlist_cap=5,
        account_playlist_items_cap=1,
    )
    engine = get_engine(settings)
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    quota_service = QuotaService(engine, settings)
    planner = QuotaPlanner(quota_service)
    limiter = PrincipalLimiter(engine, settings)

    # First-page failure releases quota reservation
    with session_scope(engine) as session:
        cache = CacheStore(ScopedSession(session, alice))
        loader_fail = AccountSignalsLoader(
            provider=_PagingTestProvider(fail_on_first_page=True),  # type: ignore[arg-type]
            cache=cache,
            planner=planner,
            limiter=limiter,
            settings=settings,
        )
        with pytest.raises(AppError) as first_err:
            await loader_fail.load(alice, frozenset({SignalKind.LIKED_VIDEOS}), like_cap=2)
        assert first_err.value.code is ErrorCode.UPSTREAM_ERROR
    assert quota_service.remaining().common_used == 0

    # Mid-stream page-2 failure marks liked_videos partial_provider and hits caps on subs/items
    with session_scope(engine) as session:
        cache = CacheStore(ScopedSession(session, alice))
        loader_partial = AccountSignalsLoader(
            provider=_PagingTestProvider(fail_on_second_page=True),  # type: ignore[arg-type]
            cache=cache,
            planner=planner,
            limiter=limiter,
            settings=settings,
        )
        signals = await loader_partial.load(
            alice,
            frozenset(
                {SignalKind.LIKED_VIDEOS, SignalKind.SUBSCRIPTIONS, SignalKind.PLAYLIST_ITEMS}
            ),
            like_cap=5,
            playlist_ids=("PL0000000000000001",),
        )

    assert signals.liked_videos is not None
    assert signals.liked_videos.coverage.source == "partial_provider"
    assert signals.liked_videos.coverage.truncation_reason == "fetch_interrupted"
    assert signals.subscriptions is not None
    assert signals.subscriptions.coverage.truncation_reason == "subscription_cap_reached"
    assert signals.playlist_items is not None
    assert (
        signals.playlist_items["PL0000000000000001"].coverage.truncation_reason
        == "playlist_items_cap_reached"
    )
