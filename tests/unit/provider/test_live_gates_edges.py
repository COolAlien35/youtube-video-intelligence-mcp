"""Fail-closed policy gate tests for LiveAccountProvider and LivePlaylistWriteProvider."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.common.errors import PolicyGateClosedError
from yt_intel.config import Settings, get_settings
from yt_intel.provider.account_live import LiveAccountProvider
from yt_intel.provider.account_live import PolicyGateClosedError as AccGateErr
from yt_intel.provider.write_live import LivePlaylistWriteProvider

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.unit, pytest.mark.security]


class _FakeTokenSource:
    def access_token(self, principal: Principal, *, required_scopes: Any = ()) -> str:
        return "FAKE_access_token"


def test_live_account_and_write_providers_fail_closed_by_default() -> None:
    settings = Settings(_env_file=None)
    with pytest.raises(AccGateErr) as acc_exc:
        LiveAccountProvider(settings, _FakeTokenSource())
    assert acc_exc.value.code == ErrorCode.POLICY_GATE_CLOSED

    with pytest.raises(PolicyGateClosedError) as write_exc:
        LivePlaylistWriteProvider(_FakeTokenSource(), settings)  # type: ignore[arg-type]
    assert write_exc.value.code == ErrorCode.POLICY_GATE_CLOSED


async def test_live_account_provider_fails_without_evidence_and_maps_http_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        # Even with booleans True, missing written evidence keeps PolicyGates closed
        booleans_only = Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            live_youtube_enabled=True,
            pol_04_open=True,
            pol_05_open=True,
            pol_07_open=True,
            pol_08_open=True,
        )
        with pytest.raises(AccGateErr):
            LiveAccountProvider(booleans_only, _FakeTokenSource())

        def handler(request: httpx.Request) -> httpx.Response:
            if "bad-json" in str(request.url):
                return httpx.Response(200, json=["not-a-dict"])
            return httpx.Response(
                403,
                json={"error": {"errors": [{"reason": "insufficientPermissions"}]}},
            )

        open_stub = SimpleNamespace(
            live_youtube_enabled=True,
            pol_04_open=True,
            pol_04_evidence="POL-104",
            pol_05_open=True,
            pol_05_evidence="POL-105",
            pol_07_open=True,
            pol_07_evidence="POL-107",
            pol_08_open=True,
            pol_08_evidence="POL-108",
        )
        async with httpx.AsyncClient(
            base_url="https://www.googleapis.com/youtube/v3",
            transport=httpx.MockTransport(handler),
        ) as http:
            provider = LiveAccountProvider(
                open_stub,  # type: ignore[arg-type]
                _FakeTokenSource(),
                http_client=http,
            )
            principal = Principal("https://issuer.example", "alice")

            with pytest.raises(AppError) as exc_403:
                await provider.list_liked_videos(principal)
            assert exc_403.value.code in {ErrorCode.FORBIDDEN, ErrorCode.UPSTREAM_ERROR}

            with pytest.raises(AppError) as exc_shape:
                await provider._get_json(principal, "/bad-json", {})
            assert exc_shape.value.code == ErrorCode.UPSTREAM_ERROR
    finally:
        get_settings.cache_clear()
