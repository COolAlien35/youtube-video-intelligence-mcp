"""Person C FR-4 acceptance through the authenticated MCP transport."""

import json

import pytest
from tests.support.account_fixture_builder import build_account_set, write_json
from tests.support.account_mcp import PERIOD, ROOT, account_app

from yt_intel.quota import QuotaPlan


def request(source="liked_videos", **extra):
    return {"source": source, "period": PERIOD} | extra


@pytest.mark.parametrize(
    "source,unit,basis",
    [
        ("liked_videos", "videos", "video_published_at"),
        ("subscriptions", "subscriptions", "subscription_created_at"),
        ("playlist_items", "playlist items", "playlist_item_added_at"),
    ],
)
async def test_labels_utc_boundaries_and_real_enrichment(tmp_path, source, unit, basis):
    async with account_app(tmp_path) as ctx:
        assert (await ctx.browser.post("/mcp")).status_code == 401
        assert (await ctx.connect("alpha")).status_code == 200
        extra = {"playlist_id": "PLSYN_set_a_0"} if source == "playlist_items" else {}
        result = await ctx.call("alpha", args=request(source, **extra))
        assert result["ok"], result
        data = result["data"]
        assert (data["source"], data["unit"], data["time_basis"], data["timezone"]) == (
            source,
            unit,
            basis,
            "UTC",
        )
        assert data["metrics"]["daily_counts"] == {
            "2026-01-01": {
                "liked_videos": 6,
                "subscriptions": 1,
                "playlist_items": 2,
            }[source]
        }
        assert data["coverage"]["source"] == source
        assert {"fetched_count", "reported_total", "cap", "truncated", "truncation_reason"} <= data[
            "coverage"
        ].keys()
        assert "liked_at" not in json.dumps(data)
        assert "watch_time" not in data["metrics"]
        if source == "subscriptions":
            assert data["metrics"]["duration_bands"] == "not_applicable"
            assert data["metrics"]["categories"] == "not_applicable"
        if source == "playlist_items":
            assert data["enrichment"]["available"] == 3
            assert ctx.provider.calls["get_videos"] == 1
        if source == "liked_videos":
            assert any("published, not when" in note for note in data["qualifiers"])


async def test_all_duration_edges_and_unknown_category(tmp_path):
    directory = build_account_set(tmp_path / "fixtures")
    raw = json.loads((directory / "likes.json").read_text())
    for item in raw["items"]:
        item["snippet"]["publishedAt"] = "2026-01-01T00:00:00Z"
        item["snippet"].pop("categoryId", None)
    write_json(directory / "likes.json", raw)
    async with account_app(tmp_path / "db", sets={"alpha": directory}) as ctx:
        await ctx.connect("alpha")
        data = (await ctx.call("alpha", args=request()))["data"]
        assert data["metrics"]["duration_bands"] == {
            "under_10m": 1,
            "10_to_under_30m": 2,
            "30_to_60m": 3,
            "over_60m": 1,
            "unknown": 1,
        }
        assert data["metrics"]["categories"]["buckets"] == [
            {"id": "unknown", "count": 8, "share": 1.0, "name": None},
        ]


async def test_large_sample_truncated_and_not_cached(tmp_path):
    directory = build_account_set(tmp_path / "fixtures", count=1005)
    async with account_app(tmp_path / "db", sets={"alpha": directory}) as ctx:
        await ctx.connect("alpha")
        for _ in range(2):
            data = (await ctx.call("alpha", args=request()))["data"]
            coverage = data["coverage"]
            assert coverage["fetched_count"] == coverage["cap"] == 1000
            assert coverage["truncated"] and coverage["truncation_reason"]
            assert not coverage["from_cache"]
            assert any("1,000" in note for note in data["qualifiers"])
        assert ctx.provider.calls["list_liked_videos"] == 2


async def test_empty_and_comparison_without_invented_percentage(tmp_path):
    async with account_app(tmp_path, sets={"alpha": ROOT / "account/empty"}) as ctx:
        await ctx.connect("alpha")
        data = (await ctx.call("alpha", args=request()))["data"]
        assert data["insufficient_data"] and data["insufficient_reason"]
        assert data["metrics"]["comparison"]["relative_change"] is None
        assert any("zero valid" in note for note in data["qualifiers"])
        assert not any("search" in method for method in ctx.provider.calls)


async def test_unconnected_and_revoked_accounts_fail_before_provider(tmp_path):
    async with account_app(tmp_path) as ctx:
        result = await ctx.call("alpha", args=request())
        assert result["error"]["details"]["reason"] == "not_connected"
        assert not ctx.provider.calls
        await ctx.connect("alpha")
        ctx.google.revoked = True
        result = await ctx.call("alpha", args=request())
        assert result["error"]["details"]["reason"] == "invalid_grant"
        assert not ctx.provider.calls


async def test_quota_rejected_before_any_account_fetch(tmp_path):
    async with account_app(tmp_path) as ctx:
        await ctx.connect("alpha")
        from yt_intel.common import Principal

        principal = Principal(ctx.issuer.issuer, "alpha")
        hold = ctx.service.planner.reserve(principal, QuotaPlan(2000))
        try:
            result = await ctx.call("alpha", args=request())
            assert result["error"]["code"] == "QUOTA_EXCEEDED"
            assert not ctx.provider.calls
        finally:
            hold.release()


async def test_invalid_playlist_timestamp_is_excluded_and_qualified(tmp_path):
    directory = build_account_set(tmp_path / "fixtures")
    invalid = json.loads((ROOT / "account/playlist_items_invalid_timestamps.json").read_text())
    write_json(directory / "PLSYN_set_a_0.json", invalid)
    async with account_app(tmp_path / "db", sets={"alpha": directory}) as ctx:
        await ctx.connect("alpha")
        data = (
            await ctx.call(
                "alpha",
                args=request(
                    "playlist_items",
                    playlist_id="PLSYN_set_a_0",
                ),
            )
        )["data"]
        assert data["metrics"]["excluded_invalid_timestamp"] == 1
        assert data["metrics"]["count"] == 2
        assert any("invalid timestamps" in note for note in data["qualifiers"])
