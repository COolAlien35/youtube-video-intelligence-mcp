"""Edge-case unit tests for TokenSource and OAuthRefreshResult redaction."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.security.crypto import KeyRing, encrypt_token
from yt_intel.security.token_source import (
    OAuthRefreshResult,
    ReauthorizationRequiredError,
    TokenSource,
)

pytestmark = [pytest.mark.unit, pytest.mark.security]


def test_oauth_refresh_result_repr_never_leaks_access_token() -> None:
    secret_a = "FAKE_" + "secret_access_123"
    secret_r = "FAKE_" + "refresh"
    res = OAuthRefreshResult(secret_a, secret_r)
    rendered = repr(res)
    assert secret_a not in rendered
    assert secret_r not in rendered
    assert "<redacted>" in rendered


def test_token_source_handles_incomplete_grant_and_invalid_grant_error() -> None:
    principal = Principal("https://issuer.example", "alice")
    ring = KeyRing({1: b"A" * 32}, active_version=1)

    incomplete_grant = SimpleNamespace(
        status="active",
        granted_scopes="https://www.googleapis.com/auth/youtube.readonly",
        ciphertext=None,
        nonce=b"n",
        key_version=1,
    )

    class _GrantRepoStub:
        def __init__(self, row: object) -> None:
            self._row = row

        def get(self, p: Principal) -> object:
            return self._row

    class _OAuthStub:
        def refresh_access_token(self, refresh_token: str) -> OAuthRefreshResult:
            raise AppError(ErrorCode.AUTH_EXPIRED_OR_REVOKED, "revoked")

    src_incomplete = TokenSource(
        _GrantRepoStub(incomplete_grant),  # type: ignore[arg-type]
        ring,
        _OAuthStub(),
    )
    with pytest.raises(ReauthorizationRequiredError) as inc_exc:
        src_incomplete.access_token(principal)
    assert inc_exc.value.reason == "not_connected"

    blob = encrypt_token("FAKE_refresh", principal=principal, keyring=ring)
    active_grant = SimpleNamespace(
        status="active",
        granted_scopes="https://www.googleapis.com/auth/youtube.readonly",
        ciphertext=blob.ciphertext,
        nonce=blob.nonce,
        key_version=blob.key_version,
        account_ref="acct_1",
    )
    src_revoked = TokenSource(
        _GrantRepoStub(active_grant),  # type: ignore[arg-type]
        ring,
        _OAuthStub(),
    )
    with pytest.raises(ReauthorizationRequiredError) as rev_exc:
        src_revoked.access_token(principal)
    assert rev_exc.value.reason == "invalid_grant"
