"""Unit tests for AccountSignalsLoader empty want, cache error resilience, and JSON helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from yt_intel.account.loader import AccountSignalsLoader, _json_safe, _parse_dt
from yt_intel.account.types import AccountSignals, SignalKind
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


def test_json_safe_and_parse_dt_helpers() -> None:
    dt = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    payload = _json_safe({"items": [1, (2, dt)], 3: {"nested": dt}})
    assert payload == {
        "items": [1, [2, dt.isoformat()]],
        "3": {"nested": dt.isoformat()},
    }
    assert _parse_dt(12345) is None
    assert _parse_dt("not-an-iso-timestamp") is None
    assert _parse_dt(dt.isoformat()) == dt


async def test_loader_empty_want_oversized_cache_and_refresh_bypass(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "loader_cache")
    engine = get_engine(settings)
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    raw_sets: dict[str, dict[str, Any]] = {
        "alice_set": {
            "playlists": {
                "items": [
                    {
                        "id": "PL0000000000000001",
                        "snippet": {"title": "Oversized Title " + ("x" * 100)},
                        "contentDetails": {"itemCount": 1},
                    }
                ]
            }
        }
    }
    provider = FixtureAccountProvider({alice.key: "alice_set"}, raw_sets=raw_sets)
    quota = QuotaService(engine, settings)
    planner = QuotaPlanner(quota)
    limiter = PrincipalLimiter(engine, settings)

    with session_scope(engine) as session:
        # max_value_bytes=64 causes CacheStore.put to raise INVALID_INPUT AppError
        tiny_cache = CacheStore(ScopedSession(session, alice), max_value_bytes=64)
        loader = AccountSignalsLoader(
            provider=provider, cache=tiny_cache, planner=planner, limiter=limiter, settings=settings
        )

        empty = await loader.load(alice, frozenset())
        assert empty == AccountSignals()
        assert quota.remaining().common_used == 0

        loaded = await loader.load(alice, frozenset({SignalKind.PLAYLISTS}), refresh=True)
        assert loaded.playlists is not None
        assert loaded.playlists.items[0].playlist_id == "PL0000000000000001"
        assert loaded.playlists.coverage.from_cache is False
