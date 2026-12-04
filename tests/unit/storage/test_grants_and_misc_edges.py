"""Unit tests for defensive guards across storage, policy, security, and config."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.common.durations import DurationParseError, parse_iso8601_duration
from yt_intel.common.errors import ReauthorizationRequiredError as CommonReauthError
from yt_intel.config import Settings, validate_settings
from yt_intel.config.settings import _is_valid_origin
from yt_intel.google_oauth.fake import FakeGoogleOAuth
from yt_intel.policy.gates import GateId
from yt_intel.policy.ledger import ComplianceLedger, Event
from yt_intel.security import KeyRing, encrypt_token
from yt_intel.security.token_source import ReauthorizationRequiredError, TokenSource
from yt_intel.storage import GrantRepo, ScopedSession, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.unit, pytest.mark.security]


async def test_misc_guards_across_grants_ledger_durations_fake_oauth_and_config(
    tmp_path: Path,
) -> None:
    # Duration int-max-str-digits guard
    with pytest.raises(DurationParseError, match="integer size"):
        parse_iso8601_duration("PT" + ("9" * 5000) + "S")

    # FakeGoogleOAuth unknown access token raises ReauthorizationRequiredError
    fake = FakeGoogleOAuth("http://localhost:8000/oauth/google/callback")
    with pytest.raises(CommonReauthError):
        await fake.subject("unknown-token")

    # Config origin and prod wildcard checks
    assert _is_valid_origin("ftp://example.com") is False
    prod_wildcard = Settings(
        _env_file=None,
        environment="prod",
        data_dir=(tmp_path / "prod_cfg").resolve(),
        allowed_origins=["https://*.example"],
        supabase_issuer="https://issuer.example",
        supabase_audience="authenticated",
        supabase_jwks_url="https://issuer.example/jwks.json",
        token_keys="1:" + ("aa" * 32),
        active_token_key_version=1,
        google_redirect_uri="https://app.example/oauth/google/callback",
    )
    with pytest.raises(ValueError, match="wildcard origins are prohibited in prod"):
        validate_settings(prod_wildcard)

    # DB setup for GrantRepo, ComplianceLedger, and TokenSource
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "misc_db"))
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    ring = KeyRing({1: b"\x11" * 32}, active_version=1)
    blob = encrypt_token("refresh-secret", principal=alice, keyring=ring)

    with session_scope(engine) as session:
        repo = GrantRepo(ScopedSession(session, alice))
        with pytest.raises(AppError) as empty_ref:
            repo.save(alice, "   ", ["read"], blob)
        assert empty_ref.value.code is ErrorCode.INVALID_INPUT
        repo.save(
            alice,
            "acct-1",
            ["https://www.googleapis.com/auth/youtube.readonly"],
            blob,
        )

    ledger = ComplianceLedger(engine)
    with pytest.raises(ValueError, match="require a gate"):
        ledger.record(Event.GATE_OPENED, gate=None)

    class _ReauthOAuth:
        def refresh_access_token(self, _refresh: str) -> object:
            raise ReauthorizationRequiredError("invalid_grant")

    class _UpstreamFailOAuth:
        def refresh_access_token(self, _refresh: str) -> object:
            raise AppError(
                ErrorCode.UPSTREAM_ERROR, "upstream timeout", details={"reason": "timeout"}
            )

    with session_scope(engine) as session:
        scoped = ScopedSession(session, alice)
        ts_reauth = TokenSource(GrantRepo(scoped), ring, _ReauthOAuth())  # type: ignore[arg-type]
        with pytest.raises(ReauthorizationRequiredError):
            ts_reauth.access_token(alice)

        ts_upstream = TokenSource(GrantRepo(scoped), ring, _UpstreamFailOAuth())  # type: ignore[arg-type]
        with pytest.raises(AppError) as up_err:
            ts_upstream.access_token(alice)
        assert up_err.value.code is ErrorCode.UPSTREAM_ERROR
        _ = GateId.POL_01
