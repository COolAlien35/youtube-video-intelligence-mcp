"""Read-only, non-sensitive MCP resources exposed by the server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from yt_intel.config import get_settings

if TYPE_CHECKING:
    from mcp.server import MCPServer

_SKILL_PATH = Path(__file__).resolve().parents[3] / "skills" / "video-to-playlist" / "SKILL.md"


def register_resources(server: MCPServer[None]) -> None:
    """Register non-sensitive policy, quota, and skill MCP resources."""

    @server.resource(
        "yt-intel://policy/status",
        name="policy_status",
        description="Current live YouTube read and playlist write policy-gate state.",
        mime_type="application/json",
    )
    def policy_status_resource() -> str:
        settings = get_settings()
        return json.dumps(
            {
                "live_youtube_enabled": settings.live_youtube_enabled,
                "playlist_writes_enabled": settings.playlist_writes_enabled,
                "mode": "live"
                if (settings.live_youtube_enabled or settings.playlist_writes_enabled)
                else "fixture_only",
            }
        )

    @server.resource(
        "yt-intel://quota/limits",
        name="quota_limits",
        description="Configured daily quota caps, account signal bounds, and approval TTL.",
        mime_type="application/json",
    )
    def quota_limits_resource() -> str:
        settings = get_settings()
        return json.dumps(
            {
                "quota_common_daily_cap": settings.quota_common_daily_cap,
                "quota_search_daily_cap": settings.quota_search_daily_cap,
                "max_playlist_items": settings.max_playlist_items,
                "approval_ttl_seconds": settings.approval_ttl_seconds,
                "account_like_cap": settings.account_like_cap,
                "account_subscription_cap": settings.account_subscription_cap,
                "account_playlist_cap": settings.account_playlist_cap,
            }
        )

    @server.resource(
        "yt-intel://skills/video-to-playlist",
        name="video_to_playlist_skill",
        description="Workflow specification for the video-to-playlist Agent Skill.",
        mime_type="text/markdown",
    )
    def video_to_playlist_skill_resource() -> str:
        if _SKILL_PATH.is_file():
            return _SKILL_PATH.read_text(encoding="utf8")
        return "# video-to-playlist\n\nSkill specification file not bundled.\n"
