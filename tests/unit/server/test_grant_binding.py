"""Unit tests for StoredGrants and configured_link in yt_intel.server.grant_binding."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from yt_intel.common import Principal
from yt_intel.config import Settings
from yt_intel.security.crypto import EncryptedBlob
from yt_intel.server.grant_binding import StoredGrants, configured_link
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import CacheEntryRecord, GoogleGrantRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "data_dir": tmp_path / "data",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_stored_grants_round_trip_incomplete_error_and_cache_purge(tmp_path: Path) -> None:
    engine = get_engine(_settings(tmp_path))
    init_db(engine)
    store = StoredGrants(engine)
    alice = Principal("https://issuer.example", "alice")
    bob = Principal("https://issuer.example", "bob")
    now = datetime.now(UTC)

    assert store.get(alice, "acct_missing") is None

    blob = EncryptedBlob(1, b"nonce-123456", b"cipher-bytes")
    store.save(alice, "sub_a", frozenset({"openid", "youtube.readonly"}), blob)
    loaded = store.get(alice, "sub_a")
    assert loaded == ("sub_a", blob)

    with session_scope(engine) as session:
        session.add_all(
            [
                CacheEntryRecord(
                    principal_key=alice.key,
                    category="account_liked",
                    canonical_resource_id="likes",
                    fetched_at=now,
                    expires_at=now + timedelta(hours=1),
                    payload="{}",
                ),
                CacheEntryRecord(
                    principal_key=alice.key,
                    category="public_video",
                    canonical_resource_id="vid1",
                    fetched_at=now,
                    expires_at=now + timedelta(hours=1),
                    payload="{}",
                ),
                CacheEntryRecord(
                    principal_key=bob.key,
                    category="account_liked",
                    canonical_resource_id="likes",
                    fetched_at=now,
                    expires_at=now + timedelta(hours=1),
                    payload="{}",
                ),
            ]
        )

    store.delete(alice, "sub_a")
    assert store.get(alice, "sub_a") is None

    with session_scope(engine) as session:
        alice_cats = {
            r.category
            for r in session.scalars(
                select(CacheEntryRecord).where(CacheEntryRecord.principal_key == alice.key)
            )
        }
        bob_cats = {
            r.category
            for r in session.scalars(
                select(CacheEntryRecord).where(CacheEntryRecord.principal_key == bob.key)
            )
        }
        assert alice_cats == {"public_video"}
        assert bob_cats == {"account_liked"}

        # Incomplete grant row raises ValueError
        session.add(
            GoogleGrantRecord(
                principal_key=alice.key,
                account_ref="broken",
                ciphertext=None,
                nonce=b"n",
                key_version=1,
                granted_scopes="",
                status="active",
            )
        )
    with pytest.raises(ValueError, match="Incomplete encrypted grant"):
        store.get(alice, "broken")
    engine.dispose()


async def test_configured_link_handles_none_and_configured_google_client(tmp_path: Path) -> None:
    async with configured_link(_settings(tmp_path), None) as link_none:
        assert link_none is None

    key = base64.b64encode(b"A" * 32).decode("ascii")
    configured_settings = _settings(
        tmp_path / "oauth",
        google_client_id="cid",
        google_client_secret=SecretStr("FAKE_secret"),
        google_redirect_uri="https://app.example/cb",
        token_keys=SecretStr(json.dumps({"1": key})),
    )
    async with configured_link(configured_settings, None) as link_obj:
        assert link_obj is not None
        resp = link_obj.start(Principal("https://issuer.example", "alice"))
        assert urlsplit(resp.headers["location"]).netloc == "accounts.google.com"
