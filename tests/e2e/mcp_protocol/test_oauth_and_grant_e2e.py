"""End-to-end Streamable HTTP MCP test for Google OAuth linking, analytical tools, and deletion."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.client import ClientSession
from mcp.client.streamable_http import streamable_http_client
from tests.support.proposal_flow import ORIGIN, ProposalFlowAdapter

from yt_intel.config import get_settings

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

pytestmark = [pytest.mark.e2e, pytest.mark.security]


@asynccontextmanager
async def _authed_mcp_session(app: object, token: str) -> AsyncIterator[ClientSession]:
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app),  # type: ignore[arg-type]
            base_url=ORIGIN,
            headers={"Authorization": f"Bearer {token}"},
        ) as client,
        streamable_http_client(f"{ORIGIN}/mcp", http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        yield session


async def test_e2e_oauth_grant_binding_mcp_tools_and_full_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    adapter = ProposalFlowAdapter(tmp_path)
    try:
        app = adapter._build_app()
        async with app.router.lifespan_context(app):
            adapter._bind_app_state(app)

            # 1. Link Google via real HTTP OAuth start -> callback endpoints
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app), base_url=ORIGIN
            ) as http:
                start_resp = await http.get(
                    "/oauth/google/start",
                    headers={"Authorization": "Bearer " + adapter.issuer.mint("alpha")},
                )
                assert start_resp.status_code == 302
                query = parse_qs(urlsplit(start_resp.headers["location"]).query)
                code = adapter.google.authorize(query["code_challenge"][0], "user_alpha")
                cb_resp = await http.get(
                    "/oauth/google/callback",
                    params={"code": code, "state": query["state"][0]},
                )
                assert cb_resp.status_code == 200
                assert cb_resp.json()["connected"] is True

            # 2. Authenticate over Streamable HTTP MCP and exercise tools + resources
            async with _authed_mcp_session(app, adapter.issuer.mint("alpha")) as session:
                pol_res = await session.read_resource("yt-intel://policy/status")
                pol_data = json.loads(pol_res.contents[0].text)
                assert pol_data["live_youtube_enabled"] is False
                assert pol_data["playlist_writes_enabled"] is False

                eng_res = await session.call_tool(
                    "engagement_analysis",
                    {
                        "source": "liked_videos",
                        "period": {"start": "2026-01-01", "end": "2027-01-01"},
                    },
                )
                assert eng_res.structured_content is not None
                assert eng_res.structured_content["ok"] is True, eng_res.structured_content

                rec_res = await session.call_tool("recommendations", {"max_results": 3})
                assert rec_res.structured_content is not None
                assert rec_res.structured_content["ok"] is True
                assert rec_res.structured_content["data"]["items"]

                seed_id = next(iter(adapter.read_provider.videos))
                sv_res = await session.call_tool("similar_videos", {"seed": seed_id})
                assert sv_res.structured_content is not None
                assert sv_res.structured_content["ok"] is True

                # 3. Erase principal data and verify connected recommendations immediately fail
                del_res = await session.call_tool("delete_data", {"confirm": True})
                assert del_res.structured_content is not None
                assert del_res.structured_content["ok"] is True
                assert del_res.structured_content["data"]["revoked_accounts"] >= 1

                after_del = await session.call_tool("recommendations", {"max_results": 3})
                assert after_del.structured_content is not None
                assert after_del.structured_content["ok"] is False
                assert after_del.structured_content["error"]["code"] == "AUTH_EXPIRED_OR_REVOKED"
    finally:
        adapter.close()
        get_settings.cache_clear()
