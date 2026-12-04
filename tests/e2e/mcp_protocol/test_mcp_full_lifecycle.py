"""End-to-end Streamable HTTP MCP protocol tests across resources and tool catalog."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from tests.support.mcp_client import mcp_client_app, mcp_session

from yt_intel.config import get_settings

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.e2e


async def test_mcp_real_client_reads_quota_resource_and_exercises_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YT_INTEL_MAX_PLAYLIST_ITEMS", "8")
    get_settings.cache_clear()
    try:
        async with (
            mcp_client_app(tmp_path, settings_overrides={"max_playlist_items": 8}) as (app, issuer),
            mcp_session(app, issuer, subject="alice") as session,
        ):
            quota_res = await session.read_resource("yt-intel://quota/limits")
            quota_payload = json.loads(quota_res.contents[0].text)
            assert quota_payload["max_playlist_items"] == 8
            assert quota_payload["quota_common_daily_cap"] == 2000

            ch_ok = await session.call_tool("similar_channels", {"channel": "@syn_prism"})
            assert ch_ok.structured_content is not None
            assert ch_ok.structured_content["ok"] is True

            ch_bad = await session.call_tool("similar_channels", {"channel": "not valid"})
            assert ch_bad.structured_content is not None
            assert ch_bad.structured_content["ok"] is False
            assert ch_bad.structured_content["error"]["code"] == "INVALID_INPUT"

            for tool_name, args in (
                ("recommendations", {}),
                (
                    "engagement_analysis",
                    {
                        "source": "liked_videos",
                        "period": {"start": "2026-01-01", "end": "2026-02-01"},
                    },
                ),
            ):
                res = await session.call_tool(tool_name, args)
                assert res.structured_content is not None
                assert res.structured_content["ok"] is False
                assert res.structured_content["error"]["code"] == "AUTH_EXPIRED_OR_REVOKED"

            op_res = await session.call_tool("operation_status", {"operation_id": "op_missing"})
            assert op_res.structured_content is not None
            assert op_res.structured_content["ok"] is False
            assert op_res.structured_content["error"]["code"] == "NOT_FOUND_OR_UNAVAILABLE"

            disc_res = await session.call_tool("disconnect", {"account_ref": "missing"})
            assert disc_res.structured_content is not None
            assert disc_res.structured_content["ok"] is False

            del_unconfirmed = await session.call_tool("delete_data", {})
            assert del_unconfirmed.structured_content is not None
            assert del_unconfirmed.structured_content["ok"] is False
            assert del_unconfirmed.structured_content["error"]["code"] == "INVALID_INPUT"

            del_res = await session.call_tool("delete_data", {"confirm": True})
            assert del_res.structured_content is not None
            assert del_res.structured_content["ok"] is True
            assert del_res.structured_content["data"]["status"] == "completed"
    finally:
        get_settings.cache_clear()
