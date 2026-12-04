"""Unit tests for CacheStore validation, naive timestamps, and purge_kind edges."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from yt_intel.cache.store import CacheStore
from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.storage import ScopedSession, get_engine, init_db, session_scope
from yt_intel.storage.models import CacheEntryRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_cache_store_validation_and_empty_key_edges(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "cache"))
    init_db(engine)
    principal = Principal("https://issuer.example", "alice")

    with session_scope(engine) as session:
        scoped = ScopedSession(session, principal)
        with pytest.raises(ValueError, match="max_value_bytes"):
            CacheStore(scoped, max_value_bytes=0)

        store = CacheStore(scoped)
        assert store.get("", "key-1") is None
        assert store.get("video", "   ") is None
        assert store.purge_kind("") == 0

        with pytest.raises(AppError) as empty_kind:
            store.put(" ", "k1", {"x": 1})
        assert empty_kind.value.code is ErrorCode.INVALID_INPUT

        with pytest.raises(AppError) as zero_ttl:
            store.put("video", "k1", {"x": 1}, ttl=timedelta(0))
        assert zero_ttl.value.code is ErrorCode.INVALID_INPUT

        with pytest.raises(AppError) as non_json:
            store.put("video", "k1", {"bad": float("nan")})
        assert non_json.value.code is ErrorCode.INVALID_INPUT

        with pytest.raises(AppError) as unserializable:
            store.put("video", "k1", {"bad": object()})
        assert unserializable.value.code is ErrorCode.INVALID_INPUT


def test_cache_store_naive_datetime_and_purge_kind(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "cache2"))
    init_db(engine)
    principal = Principal("https://issuer.example", "alice")
    naive_now = datetime.now(UTC).replace(tzinfo=None)

    with session_scope(engine) as session:
        scoped = ScopedSession(session, principal)
        scoped.add(
            CacheEntryRecord(
                principal_key=principal.key,
                category="video",
                canonical_resource_id="v1",
                account_ref=None,
                fetched_at=naive_now,
                expires_at=naive_now + timedelta(hours=1),
                payload='{"ok": true}',
            )
        )
        scoped.flush()

        store = CacheStore(scoped)
        fetched = store.get("video", "v1")
        assert fetched is not None
        assert fetched.fetched_at.tzinfo is UTC
        assert fetched.value == {"ok": True}

        store.put("channel", "c1", {"id": "c1"})
        assert store.purge_kind("video") == 1
        assert store.get("video", "v1") is None
        assert store.get("channel", "c1") is not None
