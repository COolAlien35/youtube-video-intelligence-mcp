"""Boundary tests for Settings, validate_settings, and parse_token_keys."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from pydantic import SecretStr

from yt_intel.config import Settings, validate_settings
from yt_intel.config.settings import parse_token_keys

pytestmark = pytest.mark.unit


def _b64_key(val: int = 0x22) -> str:
    return base64.b64encode(bytes([val]) * 32).decode("ascii")


def _prod_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "environment": "prod",
        "data_dir": Path("/var/data").resolve(),
        "allowed_origins": ["https://app.example.com"],
        "require_https": True,
        "supabase_issuer": "https://proj.supabase.co/auth/v1",
        "supabase_jwks_url": "https://proj.supabase.co/auth/v1/.well-known/jwks.json",
        "supabase_audience": "authenticated",
        "google_client_id": "client-id.apps.googleusercontent.com",
        "google_client_secret": SecretStr("FAKE_secret"),
        "google_redirect_uri": "https://mcp.example.com/oauth/google/callback",
        "token_keys": SecretStr(json.dumps({"1": _b64_key()})),
        "active_token_key_version": 1,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("account_cache_ttl_hours", 0),
        ("account_like_cap", 0),
        ("account_subscription_cap", 0),
        ("account_playlist_cap", 0),
        ("account_playlist_items_cap", 0),
        ("max_playlists_per_run", 0),
        ("max_playlist_items", 0),
        ("max_playlist_items", 21),
        ("workflow_deadline_seconds", 0),
        ("write_max_resumes", -1),
        ("read_retry_attempts", 0),
        ("approval_ttl_seconds", 0),
        ("active_token_key_version", 0),
    ],
)
def test_validate_settings_rejects_invalid_phase5_and_phase6_bounds(field: str, value: int) -> None:
    with pytest.raises(ValueError):
        validate_settings(Settings(_env_file=None, **{field: value}))


@pytest.mark.parametrize(
    "origins",
    [
        [""],
        ["http://"],
        ["http://example.com?q=1"],
        ["http://example.com#frag"],
        ["https://*.example.com"],
    ],
)
def test_validate_settings_rejects_malformed_dev_origins(origins: list[str]) -> None:
    with pytest.raises(ValueError):
        validate_settings(Settings(_env_file=None, allowed_origins=origins))


@pytest.mark.parametrize(
    "raw",
    [
        "   ",
        "{not-json",
        "[]",
        "{}",
        json.dumps({"abc": _b64_key()}),
        json.dumps({"0": _b64_key()}),
        json.dumps({"1": ""}),
        json.dumps({"1": 123}),
        json.dumps({"1": "not-valid-base64!!!"}),
    ],
)
def test_parse_token_keys_rejects_malformed_inputs(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_token_keys(raw)


def test_validate_settings_checks_prod_https_urls() -> None:
    with pytest.raises(ValueError, match="supabase_jwks_url"):
        validate_settings(
            _prod_settings(
                supabase_jwks_url="http://proj.supabase.co/auth/v1/.well-known/jwks.json"
            )
        )
    with pytest.raises(ValueError, match="supabase_issuer"):
        validate_settings(_prod_settings(supabase_issuer="http://proj.supabase.co/auth/v1"))
    with pytest.raises(ValueError, match="supabase_jwks_url"):
        validate_settings(Settings(_env_file=None, supabase_jwks_url="not-a-url"))
    with pytest.raises(ValueError, match="google_redirect_uri"):
        validate_settings(Settings(_env_file=None, google_redirect_uri="ftp://example.com/cb"))
