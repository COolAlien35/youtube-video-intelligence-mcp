"""Regression test for TokenSource when OAuth refresh raises AppError with details=None."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.security import KeyRing, encrypt_token
from yt_intel.security.token_source import TokenSource
from yt_intel.storage import GrantRepo, ScopedSession, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.unit, pytest.mark.security, pytest.mark.regression]


def test_token_source_handles_app_error_without_details(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "ts_none"))
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    ring = KeyRing({1: b"\x11" * 32}, active_version=1)
    blob = encrypt_token("refresh-secret", principal=alice, keyring=ring)

    with session_scope(engine) as session:
        repo = GrantRepo(ScopedSession(session, alice))
        repo.save(
            alice,
            "acct-1",
            ["https://www.googleapis.com/auth/youtube.readonly"],
            blob,
        )

    class _DetailsNoneOAuth:
        def refresh_access_token(self, _refresh: str) -> object:
            raise AppError(ErrorCode.UPSTREAM_ERROR, "upstream timeout")

    with session_scope(engine) as session:
        ts = TokenSource(GrantRepo(ScopedSession(session, alice)), ring, _DetailsNoneOAuth())  # type: ignore[arg-type]
        with pytest.raises(AppError) as err:
            ts.access_token(alice)
        assert err.value.code is ErrorCode.UPSTREAM_ERROR
