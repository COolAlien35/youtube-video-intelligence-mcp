"""Unit tests for JwtVerifier.from_settings fetch/alg checks and GoogleLink/OAuth route edges."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

import httpx2 as httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from tests.support.b_auth import FakeIssuer

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.common.errors import InvalidTokenError, ReauthorizationRequiredError
from yt_intel.config import Settings
from yt_intel.google_oauth.fake import FakeGoogleOAuth
from yt_intel.security.crypto import KeyRing
from yt_intel.server.app import create_app
from yt_intel.server.auth import JwtVerifier
from yt_intel.server.oauth_routes import GoogleLink

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.unit, pytest.mark.security]
ORIGIN = "http://localhost:8000"
URI = ORIGIN + "/oauth/google/callback"


class _MemoryStore:
    def __init__(self) -> None:
        self.rows: dict[Principal, tuple[str, object]] = {}

    def save(self, principal: Principal, sub: str, scopes: object, blob: object) -> None:
        self.rows[principal] = (sub, blob)

    def get(self, principal: Principal, account_ref: str) -> tuple[str, object] | None:
        return self.rows.get(principal)

    def delete(self, principal: Principal, account_ref: str) -> None:
        self.rows.pop(principal, None)


def test_jwt_verifier_from_settings_fetch_and_algorithm_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issuer = FakeIssuer()
    iss = "https://issuer.example"
    aud = "authenticated"
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        supabase_issuer=iss,
        supabase_audience=aud,
        supabase_jwks_url="https://auth.example/.well-known/jwks.json",
    )

    class _FakeResp:
        def __init__(self, payload: object) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return self._payload

    # Non-dict JWKS response is normalized to InvalidTokenError
    monkeypatch.setattr(
        "yt_intel.server.auth.httpx.get",
        lambda url, timeout, follow_redirects: _FakeResp(["not-a-dict"]),
    )
    bad_verifier = JwtVerifier.from_settings(settings)
    with pytest.raises(InvalidTokenError):
        bad_verifier.verify(issuer.mint("alice"))

    # Valid dict JWKS response works end-to-end
    monkeypatch.setattr(
        "yt_intel.server.auth.httpx.get",
        lambda url, timeout, follow_redirects: _FakeResp(issuer.jwks()),
    )
    good_verifier = JwtVerifier.from_settings(settings)
    principal = good_verifier.verify(issuer.mint("alice"))
    assert principal == Principal(iss, "alice")

    # Algorithm mismatch between token header and JWK rejects with InvalidTokenError
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_token = jwt.encode(
        {"iss": iss, "aud": aud, "sub": "alice", "exp": 9999999999},
        rsa_key,
        algorithm="RS256",
        headers={"kid": "synthetic"},
    )
    with pytest.raises(InvalidTokenError):
        good_verifier.verify(rsa_token)


async def test_google_link_rate_limit_write_scope_and_error_callback(tmp_path: Path) -> None:
    issuer = FakeIssuer()
    google = FakeGoogleOAuth(URI)
    store = _MemoryStore()
    ring = KeyRing({1: secrets.token_bytes(32)}, active_version=1)
    flow = GoogleLink(google, ring, store, lambda _event, _p: None)
    principal = Principal("https://issuer.example", "alice")

    # include_write_scope=True appends include_granted_scopes=true
    redirect = flow.start(principal, include_write_scope=True)
    assert "include_granted_scopes=true" in redirect.headers["location"]

    # Callback with error query param raises ReauthorizationRequiredError
    app = create_app(
        Settings(_env_file=None, data_dir=tmp_path / "data", google_redirect_uri=URI),
        verifier=issuer.verifier(),
        google_link=flow,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as client:
        # /oauth/google/start?write=true rejected when playlist_writes_enabled=False
        denied = await client.get(
            "/oauth/google/start?write=true",
            headers={"Authorization": f"Bearer {issuer.mint('alice')}"},
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == ErrorCode.POLICY_GATE_CLOSED.value

        started = await client.get(
            "/oauth/google/start",
            headers={"Authorization": f"Bearer {issuer.mint('alice')}"},
        )
        assert started.status_code == 302
        state_param = started.headers["location"].split("state=")[1].split("&")[0]
        err_cb = await client.get(f"/oauth/google/callback?state={state_param}&error=access_denied")
        assert err_cb.status_code == 401
        assert err_cb.json()["code"] == ReauthorizationRequiredError().code.value

    # Exhaust pending attempts (1024) -> RATE_LIMITED
    for _ in range(1024 - len(flow.attempts)):
        flow.start(principal)
    with pytest.raises(AppError) as exc_info:
        flow.start(principal)
    assert exc_info.value.code is ErrorCode.RATE_LIMITED
