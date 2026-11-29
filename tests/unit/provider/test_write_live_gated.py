"""Unit tests for LivePlaylistWriteProvider gate enforcement (Phase 6)."""

from __future__ import annotations

import pytest

from yt_intel.common.errors import PolicyGateClosedError
from yt_intel.config.settings import Settings
from yt_intel.provider.write_live import LivePlaylistWriteProvider


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "pol_04_open": True,
        "pol_05_open": True,
        "pol_08_open": True,
        "live_youtube_enabled": True,
        "playlist_writes_enabled": True,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


class _FakeTokenSource:
    pass


def test_live_write_provider_raises_when_pol_04_closed() -> None:
    with pytest.raises(PolicyGateClosedError):
        LivePlaylistWriteProvider(
            _FakeTokenSource(),
            _settings(pol_04_open=False),  # type: ignore[arg-type]
        )


def test_live_write_provider_raises_when_pol_05_closed() -> None:
    with pytest.raises(PolicyGateClosedError):
        LivePlaylistWriteProvider(
            _FakeTokenSource(),
            _settings(pol_05_open=False),  # type: ignore[arg-type]
        )


def test_live_write_provider_raises_when_pol_08_closed() -> None:
    with pytest.raises(PolicyGateClosedError):
        LivePlaylistWriteProvider(
            _FakeTokenSource(),
            _settings(pol_08_open=False),  # type: ignore[arg-type]
        )


def test_live_write_provider_raises_when_playlist_writes_disabled() -> None:
    with pytest.raises(PolicyGateClosedError):
        LivePlaylistWriteProvider(
            _FakeTokenSource(),
            _settings(playlist_writes_enabled=False),  # type: ignore[arg-type]
        )


def test_live_write_provider_raises_when_all_gates_closed() -> None:
    with pytest.raises(PolicyGateClosedError):
        LivePlaylistWriteProvider(
            _FakeTokenSource(),  # type: ignore[arg-type]
            Settings(_env_file=None),  # all gates default False
        )
