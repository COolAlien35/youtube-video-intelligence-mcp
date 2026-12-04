"""Unit tests for AccountSignalsLoader subscriptions, playlists, and playlist_items flows."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from yt_intel.account.loader import AccountSignalsLoader
from yt_intel.account.types import SignalKind
from yt_intel.cache.store import CacheStore
from yt_intel.common.types import Principal
from yt_intel.config.settings import Settings
from yt_intel.provider.account_fixture import FixtureAccountProvider
from yt_intel.quota.limits import PrincipalLimiter
from yt_intel.quota.preflight import QuotaPlanner
from yt_intel.quota.service import QuotaService
from yt_intel.storage import ScopedSession, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


async def test_loader_loads_and_caches_subscriptions_playlists_and_items(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "loader_subs",
        account_subscription_cap=10,
        account_playlist_cap=10,
        account_playlist_items_cap=10,
    )
    engine = get_engine(settings)
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    raw_sets: dict[str, dict[str, Any]] = {
        "alice_set": {
            "subscriptions": {
                "items": [
                    {
                        "id": "SUB1",
                        "snippet": {
                            "title": "Math Channel",
                            "publishedAt": "2026-10-01T00:00:00Z",
                            "resourceId": {"channelId": "UC0000000000000000000001"},
                        },
                    }
                ]
            },
            "playlists": {
                "items": [
                    {
                        "id": "PL0000000000000001",
                        "snippet": {"title": "Linear Algebra"},
                        "contentDetails": {"itemCount": 1},
                    }
                ]
            },
            "PL0000000000000001": {
                "items": [
                    {
                        "id": "PLI1",
                        "snippet": {
                            "position": 0,
                            "publishedAt": "2026-10-02T00:00:00Z",
                            "resourceId": {"videoId": "dQw4w9WgXcQ"},
                        },
                    }
                ]
            },
        }
    }
    provider = FixtureAccountProvider({alice.key: "alice_set"}, raw_sets=raw_sets)
    planner = QuotaPlanner(QuotaService(engine, settings))
    limiter = PrincipalLimiter(engine, settings)

    kinds = frozenset({SignalKind.SUBSCRIPTIONS, SignalKind.PLAYLISTS, SignalKind.PLAYLIST_ITEMS})

    # Cold load: fetches all 3 kinds and writes to CacheStore
    with session_scope(engine) as session:
        cache = CacheStore(ScopedSession(session, alice))
        loader = AccountSignalsLoader(
            provider=provider, cache=cache, planner=planner, limiter=limiter, settings=settings
        )
        fresh = await loader.load(alice, kinds, playlist_ids=("PL0000000000000001",))

    assert fresh.subscriptions is not None
    assert fresh.subscriptions.items[0].channel_id == "UC0000000000000000000001"
    assert fresh.subscriptions.coverage.from_cache is False
    assert fresh.playlists is not None
    assert fresh.playlists.items[0].playlist_id == "PL0000000000000001"
    assert fresh.playlist_items is not None
    assert fresh.playlist_items["PL0000000000000001"].items[0].video_id == "dQw4w9WgXcQ"

    # Warm load: served entirely from cache without hitting provider
    calls_before = dict(provider.calls) if hasattr(provider, "calls") else None
    with session_scope(engine) as session:
        cache = CacheStore(ScopedSession(session, alice))
        loader = AccountSignalsLoader(
            provider=provider, cache=cache, planner=planner, limiter=limiter, settings=settings
        )
        cached = await loader.load(alice, kinds, playlist_ids=("PL0000000000000001",))

    if calls_before is not None:
        assert dict(provider.calls) == calls_before
    assert cached.subscriptions is not None and cached.subscriptions.coverage.from_cache is True
    assert cached.playlists is not None and cached.playlists.coverage.from_cache is True
    assert cached.playlist_items is not None
    assert cached.playlist_items["PL0000000000000001"].coverage.from_cache is True
