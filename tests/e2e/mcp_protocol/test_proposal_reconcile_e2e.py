"""End-to-end Streamable HTTP MCP test for proposal preview, MRTR approval/reject, and isolation."""

from __future__ import annotations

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


async def test_e2e_mcp_proposal_two_step_approval_reject_and_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    adapter = ProposalFlowAdapter(tmp_path)
    try:
        app = adapter._build_app()
        async with app.router.lifespan_context(app):
            adapter._bind_app_state(app)

            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app), base_url=ORIGIN
            ) as http:
                for subject in ("alpha", "beta"):
                    start = await http.get(
                        "/oauth/google/start",
                        headers={"Authorization": "Bearer " + adapter.issuer.mint(subject)},
                    )
                    assert start.status_code == 302
                    query = parse_qs(urlsplit(start.headers["location"]).query)
                    code = adapter.google.authorize(query["code_challenge"][0], "user_" + subject)
                    cb = await http.get(
                        "/oauth/google/callback",
                        params={"code": code, "state": query["state"][0]},
                    )
                    assert cb.status_code == 200

            async with _authed_mcp_session(app, adapter.issuer.mint("alpha")) as alpha_mcp:
                # 1. Preview proposal (zero writes)
                p1 = await alpha_mcp.call_tool(
                    "propose_playlist",
                    {"topic": "python", "max_total_seconds": 3600, "max_items": 3},
                )
                assert p1.structured_content is not None
                assert p1.structured_content["ok"] is True, p1.structured_content
                assert p1.structured_content["data"]["writes_made"] is False
                assert adapter.write_log == []
                prop_id = p1.structured_content["data"]["proposal_id"]

                # 2. Confirm round 1 issues approval handle without writing
                r1 = await alpha_mcp.call_tool("confirm_execute_playlist", {"proposal_id": prop_id})
                assert r1.structured_content is not None
                assert r1.structured_content["ok"] is True, r1.structured_content
                assert r1.structured_content["data"]["status"] == "input_required"
                handle = r1.structured_content["data"]["approval_handle"]
                assert adapter.write_log == []

                # 3. Wrong handle rejected with zero writes
                bad = await alpha_mcp.call_tool(
                    "confirm_execute_playlist",
                    {
                        "proposal_id": prop_id,
                        "decision": "approve",
                        "approval_handle": "wrong-handle",
                    },
                )
                assert bad.structured_content is not None
                assert bad.structured_content["ok"] is False
                assert bad.structured_content["error"]["code"] == "APPROVAL_INVALID"
                assert adapter.write_log == []

                # 4. Valid handle executes playlist creation
                r2 = await alpha_mcp.call_tool(
                    "confirm_execute_playlist",
                    {"proposal_id": prop_id, "decision": "approve", "approval_handle": handle},
                )
                assert r2.structured_content is not None
                assert r2.structured_content["ok"] is True, r2.structured_content
                assert r2.structured_content["data"]["state"] == "COMPLETED"
                op_id = r2.structured_content["data"]["operation_id"]
                assert adapter.write_log

                # 5. Replaying single-use handle fails
                replay = await alpha_mcp.call_tool(
                    "confirm_execute_playlist",
                    {"proposal_id": prop_id, "decision": "approve", "approval_handle": handle},
                )
                assert replay.structured_content is not None
                assert replay.structured_content["ok"] is False
                assert replay.structured_content["error"]["code"] == "APPROVAL_INVALID"

                # 6. Second proposal rejected explicitly with no additional writes
                write_count_before = len(adapter.write_log)
                p2 = await alpha_mcp.call_tool(
                    "propose_playlist",
                    {"topic": "python", "max_total_seconds": 1800, "max_items": 2},
                )
                assert p2.structured_content is not None
                prop2_id = p2.structured_content["data"]["proposal_id"]
                rej = await alpha_mcp.call_tool(
                    "confirm_execute_playlist",
                    {"proposal_id": prop2_id, "decision": "reject"},
                )
                assert rej.structured_content is not None
                assert rej.structured_content["ok"] is True
                assert rej.structured_content["data"]["state"] == "REJECTED"
                assert len(adapter.write_log) == write_count_before

                op_res = await alpha_mcp.call_tool("operation_status", {"operation_id": op_id})
                assert op_res.structured_content is not None
                assert op_res.structured_content["ok"] is True
                assert op_res.structured_content["data"]["state"] == "COMPLETED"

            # 7. Beta cannot inspect Alpha's operation or proposal
            async with _authed_mcp_session(app, adapter.issuer.mint("beta")) as beta_mcp:
                beta_op = await beta_mcp.call_tool("operation_status", {"operation_id": op_id})
                assert beta_op.structured_content is not None
                assert beta_op.structured_content["ok"] is False
                assert beta_op.structured_content["error"]["code"] == "NOT_FOUND_OR_UNAVAILABLE"
    finally:
        adapter.close()
        get_settings.cache_clear()
