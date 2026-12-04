"""Unit tests for read-only MCP resources in yt_intel.tools.resources."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from mcp.server import MCPServer

import yt_intel.tools.resources as resources_mod
from yt_intel.config import get_settings
from yt_intel.tools.resources import register_resources

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


async def test_register_resources_exposes_policy_quota_and_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("YT_INTEL_QUOTA_COMMON_DAILY_CAP", "1234")
    monkeypatch.setenv("YT_INTEL_MAX_PLAYLIST_ITEMS", "7")
    get_settings.cache_clear()
    try:
        server = MCPServer("resources-test")
        register_resources(server)

        listed = await server.list_resources()
        uris = {str(r.uri) for r in listed}
        assert uris == {
            "yt-intel://policy/status",
            "yt-intel://quota/limits",
            "yt-intel://skills/video-to-playlist",
        }

        policy_blocks = list(await server.read_resource("yt-intel://policy/status"))
        policy_data = json.loads(policy_blocks[0].content)
        assert policy_data == {
            "live_youtube_enabled": False,
            "playlist_writes_enabled": False,
            "mode": "fixture_only",
        }

        quota_blocks = list(await server.read_resource("yt-intel://quota/limits"))
        quota_data = json.loads(quota_blocks[0].content)
        assert quota_data["quota_common_daily_cap"] == 1234
        assert quota_data["max_playlist_items"] == 7

        skill_blocks = list(await server.read_resource("yt-intel://skills/video-to-playlist"))
        assert "video-to-playlist" in skill_blocks[0].content
    finally:
        get_settings.cache_clear()


async def test_skill_resource_handles_missing_skill_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resources_mod, "_SKILL_PATH", tmp_path / "missing" / "SKILL.md")
    server = MCPServer("resources-missing-skill")
    register_resources(server)

    blocks = list(await server.read_resource("yt-intel://skills/video-to-playlist"))
    assert "Skill specification file not bundled" in blocks[0].content
