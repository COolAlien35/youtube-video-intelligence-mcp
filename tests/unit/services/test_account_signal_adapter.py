"""Unit tests for AccountSignalAdapter projecting shared loader signals onto FR-4."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from yt_intel.account.types import AccountSignals, Coverage, SignalKind, SignalSet
from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.provider.account_models import LikedVideo, PlaylistItem, Subscription
from yt_intel.services.account_signal_adapter import AccountSignalAdapter

pytestmark = pytest.mark.unit


class _StubLoader:
    def __init__(self, result: AccountSignals) -> None:
        self._result = result
        self.calls: list[tuple[Principal, frozenset[SignalKind], tuple[str, ...], int]] = []

    async def load(
        self,
        principal: Principal,
        kinds: frozenset[SignalKind],
        *,
        playlist_ids: Any = (),
        like_cap: int = 1000,
    ) -> AccountSignals:
        self.calls.append((principal, kinds, tuple(playlist_ids), like_cap))
        return self._result


def _cov(source: str, *, from_cache: bool = False) -> Coverage:
    return Coverage(
        source=source,
        unit="videos",
        time_basis="video_published_at",
        fetched_count=1,
        reported_total=1,
        cap=1000,
        truncated=False,
        truncation_reason=None,
        fetched_at=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
        from_cache=from_cache,
    )


async def test_account_signal_adapter_projects_all_three_sources() -> None:
    now = datetime(2026, 10, 1, 8, 0, tzinfo=UTC)
    principal = Principal("https://issuer.example", "alice")

    liked = LikedVideo(
        video_id="SYNV_000001",
        title="Video",
        description=None,
        tags=None,
        category_id="27",
        channel_id="UC_1",
        channel_title="Channel",
        duration_seconds=420,
        video_published_at=now,
    )
    sub = Subscription(
        subscription_id="sub_1",
        channel_id="UC_2",
        channel_title="SubChannel",
        subscription_created_at=now,
    )
    pitem = PlaylistItem(
        playlist_item_id="pi_1",
        video_id="SYNV_000002",
        position=0,
        playlist_item_added_at=now,
    )

    signals = AccountSignals(
        liked_videos=SignalSet(items=(liked,), coverage=_cov("liked_videos", from_cache=True)),
        subscriptions=SignalSet(items=(sub,), coverage=_cov("subscriptions")),
        playlist_items={"PL_1": SignalSet(items=(pitem,), coverage=_cov("playlist_items"))},
    )
    adapter = AccountSignalAdapter(_StubLoader(signals))  # type: ignore[arg-type]

    likes_out = await adapter.load(principal, frozenset({"liked_videos"}), like_cap=500)
    assert likes_out["liked_videos"].coverage.from_cache is True
    assert likes_out["liked_videos"].items[0].video_id == "SYNV_000001"
    assert likes_out["liked_videos"].items[0].duration_seconds == 420

    subs_out = await adapter.load(principal, frozenset({"subscriptions"}))
    assert subs_out["subscriptions"].items[0].channel_id == "UC_2"

    pl_out = await adapter.load(principal, frozenset({"playlist_items"}), playlist_ids=("PL_1",))
    assert pl_out["playlist_items"].items[0].video_id == "SYNV_000002"


async def test_account_signal_adapter_raises_when_signal_missing() -> None:
    principal = Principal("https://issuer.example", "alice")
    adapter = AccountSignalAdapter(_StubLoader(AccountSignals()))  # type: ignore[arg-type]

    with pytest.raises(AppError) as exc_info:
        await adapter.load(principal, frozenset({"liked_videos"}))
    assert exc_info.value.code == ErrorCode.UPSTREAM_ERROR
