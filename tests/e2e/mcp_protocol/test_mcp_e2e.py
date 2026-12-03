"""End-to-end MCP protocol tests over Streamable HTTP using the real MCP SDK client."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import httpx2
import pytest
from tests.support.mcp_client import mcp_client_app, mcp_session

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.e2e

_EXPECTED_TOOLS = {
    "similar_videos",
    "similar_channels",
    "recommendations",
    "engagement_analysis",
    "propose_playlist",
    "confirm_execute_playlist",
    "operation_status",
    "disconnect",
    "disconnect_google",
    "delete_data",
}


_EXPECTED_RESOURCES = {
    "yt-intel://policy/status",
    "yt-intel://quota/limits",
    "yt-intel://skills/video-to-playlist",
}


async def test_mcp_protocol_handshake_tools_auth_origin_and_concurrency(tmp_path: Path) -> None:
    async with mcp_client_app(tmp_path) as (app, issuer):
        # Unauthenticated request returns 401 with WWW-Authenticate
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app), base_url="http://localhost:8000"
        ) as raw_client:
            unauth = await raw_client.post(
                "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}
            )
            assert unauth.status_code == 401
            assert "www-authenticate" in {k.lower() for k in unauth.headers}

            # Disallowed Origin returns 403
            bad_origin = await raw_client.post(
                "/mcp",
                headers={
                    "Authorization": f"Bearer {issuer.mint()}",
                    "Origin": "https://evil.example",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert bad_origin.status_code == 403

        # Real MCP SDK client session: list tools + valid/invalid calls + concurrent clients
        async def _run_client(subject: str) -> list[str]:
            async with mcp_session(app, issuer, subject=subject) as session:
                tools = await session.list_tools()
                names = [t.name for t in tools.tools]
                assert set(names) == _EXPECTED_TOOLS

                resources = await session.list_resources()
                uris = {str(r.uri) for r in resources.resources}
                assert uris == _EXPECTED_RESOURCES
                policy_res = await session.read_resource("yt-intel://policy/status")
                policy_payload = json.loads(policy_res.contents[0].text)
                assert policy_payload["live_youtube_enabled"] is False
                assert policy_payload["playlist_writes_enabled"] is False
                skill_res = await session.read_resource("yt-intel://skills/video-to-playlist")
                assert "video-to-playlist" in skill_res.contents[0].text

                good = await session.call_tool("similar_videos", {"seed": "SYNV_000000"})
                assert good.structured_content is not None
                assert good.structured_content["ok"] is True

                bad = await session.call_tool("similar_videos", {"seed": "not_a_valid_id"})
                assert bad.structured_content is not None
                assert bad.structured_content["ok"] is False
                assert bad.structured_content["error"]["code"] == "INVALID_INPUT"
                assert bad.structured_content["request_id"]
                return names

        res_a, res_b = await asyncio.gather(_run_client("alice"), _run_client("bob"))
        assert set(res_a) == _EXPECTED_TOOLS
        assert set(res_b) == _EXPECTED_TOOLS
