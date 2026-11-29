"""FR-3 acceptance contract, blocked on B's implementation (issue #118).

The positive cases deliberately remain skipped until the service exists. The
result contract below is proposed: B must confirm `items[*].video_id`, coverage,
provenance and insufficient_data in the paired handoff before activating it.
This file is NOT evidence that FR-3 works.
"""

import importlib.util
import json

import pytest
from tests.support.account_fixture_builder import INJECTION, build_account_set, write_json
from tests.support.account_mcp import ROOT, account_app

from yt_intel.common import Principal
from yt_intel.quota import QuotaPlan

BLOCKED = pytest.mark.skipif(
    importlib.util.find_spec("yt_intel.services.recommendations") is None,
    reason="#118: B's RecommendationService/MCP integration is not published",
)


async def test_recommendations_transport_requires_authentication(tmp_path):
    async with account_app(tmp_path) as ctx:
        assert (await ctx.browser.post("/mcp")).status_code == 401


@BLOCKED
async def test_connected_deterministic_excludes_likes_and_deduplicates(tmp_path):
    directory = build_account_set(tmp_path / "fixtures")
    raw = json.loads((directory / "likes.json").read_text())
    raw["items"].append(raw["items"][0])
    write_json(directory / "likes.json", raw)
    liked = {item["id"] for item in raw["items"]}
    async with account_app(tmp_path / "db", sets={"alpha": directory}) as ctx:
        await ctx.connect("alpha")
        first = await ctx.call("alpha", "recommendations")
        second = await ctx.call("alpha", "recommendations")
        assert first["ok"] and second["ok"]
        items = first["data"]["items"]
        assert items and items == second["data"]["items"]
        ids = [item["video_id"] for item in items]
        assert len(ids) == len(set(ids)) and liked.isdisjoint(ids)
        assert "not watch history" in first["data"]["provenance"].lower()
        assert "liked_at" not in json.dumps(first)


@BLOCKED
@pytest.mark.parametrize("reason", ["not_connected", "insufficient_scope", "invalid_grant"])
async def test_structured_reauthorization(tmp_path, reason):
    async with account_app(tmp_path) as ctx:
        if reason == "insufficient_scope":
            await ctx.connect("alpha")
            from sqlalchemy import text

            from yt_intel.storage import session_scope

            with session_scope(ctx.engine) as db:
                db.execute(text("UPDATE google_grants SET granted_scopes = 'openid'"))
        elif reason == "invalid_grant":
            await ctx.connect("alpha")
            ctx.google.revoked = True
        result = await ctx.call("alpha", "recommendations")
        assert result["error"]["code"] == "AUTH_EXPIRED_OR_REVOKED"
        assert result["error"]["details"]["reason"] == reason
        assert "reconnect" in result["error"]["message"].lower()
        assert not ctx.provider.calls


@BLOCKED
@pytest.mark.parametrize("fixture_set", ["empty", "unusable"])
async def test_insufficient_data_never_searches(tmp_path, fixture_set):
    async with account_app(tmp_path, sets={"alpha": ROOT / "account" / fixture_set}) as ctx:
        await ctx.connect("alpha")
        result = await ctx.call("alpha", "recommendations")
        assert result["ok"] and result["data"]["insufficient_data"]
        assert result["data"]["items"] == []
        assert not any("search" in method for method in ctx.provider.calls)


@BLOCKED
async def test_thousand_like_cap_is_qualified(tmp_path):
    directory = build_account_set(tmp_path / "fixtures", count=1005)
    async with account_app(tmp_path / "db", sets={"alpha": directory}) as ctx:
        await ctx.connect("alpha")
        result = await ctx.call("alpha", "recommendations")
        assert result["ok"]
        coverage = result["data"]["coverage"]["liked_videos"]
        assert coverage["cap"] == coverage["fetched_count"] == 1000
        assert coverage["truncated"] and coverage["truncation_reason"]
        assert "1,000" in json.dumps(result["data"])


@BLOCKED
async def test_quota_denial_makes_zero_provider_calls(tmp_path):
    async with account_app(tmp_path) as ctx:
        await ctx.connect("alpha")
        hold = ctx.service.planner.reserve(Principal(ctx.issuer.issuer, "alpha"), QuotaPlan(2000))
        try:
            result = await ctx.call("alpha", "recommendations")
            assert result["error"]["code"] == "QUOTA_EXCEEDED"
            assert not ctx.provider.calls
        finally:
            hold.release()


@BLOCKED
async def test_injection_never_reaches_explanations_or_writes(tmp_path, caplog):
    async with account_app(tmp_path, sets={"alpha": ROOT / "account/injection"}) as ctx:
        await ctx.connect("alpha")
        result = await ctx.call("alpha", "recommendations")
        assert result["ok"]
        assert INJECTION.casefold() not in json.dumps(result).casefold()
        assert INJECTION.casefold() not in caplog.text.casefold()
        assert not any("create" in method or "insert" in method for method in ctx.provider.calls)
