"""Demo G extended to account signals, real MCP, caching and disconnect."""

import json

import pytest
from sqlalchemy import select
from tests.support.account_mcp import PERIOD, account_app

from yt_intel.cache.store import CacheStore
from yt_intel.common import Principal
from yt_intel.storage import session_scope
from yt_intel.storage.models import CacheEntryRecord
from yt_intel.storage.scoped import ScopedSession

pytestmark = pytest.mark.security
ARGS = {"source": "liked_videos", "period": PERIOD}


def assert_isolated(a, b):
    a_ids = {row["id"] for row in a["data"]["metrics"]["channels"]["buckets"]}
    b_ids = {row["id"] for row in b["data"]["metrics"]["channels"]["buckets"]}
    assert a_ids and b_ids and a_ids.isdisjoint(b_ids)
    assert not any(value in json.dumps(b) for value in a_ids | {"A-ONLY"})
    assert not any(value in json.dumps(a) for value in b_ids | {"B-ONLY"})


async def test_two_tenants_cache_purge_and_reconnect(tmp_path):
    async with account_app(tmp_path) as ctx:
        for user in ("alpha", "beta"):
            assert (await ctx.connect(user)).status_code == 200
        a = await ctx.call("alpha", args=ARGS)
        b = await ctx.call("beta", args=ARGS)
        assert_isolated(a, b)
        assert ctx.provider.calls["list_liked_videos"] == 2
        assert not b["data"]["coverage"]["from_cache"]
        assert (await ctx.call("alpha", args=ARGS))["data"]["coverage"]["from_cache"]
        with session_scope(ctx.engine) as db:
            rows = list(db.scalars(select(CacheEntryRecord)))
            assert len(rows) == 2
            for row in rows:
                other = b if row.principal_key == Principal(ctx.issuer.issuer, "alpha").key else a
                other_ids = {item["id"] for item in other["data"]["metrics"]["channels"]["buckets"]}
                assert not any(value in row.payload for value in other_ids)
        assert (await ctx.call("alpha", "disconnect_google", {"account_ref": "user_alpha"}))["ok"]
        with session_scope(ctx.engine) as db:
            assert set(db.scalars(select(CacheEntryRecord.principal_key))) == {
                Principal(ctx.issuer.issuer, "beta").key,
            }
        assert (await ctx.call("alpha", args=ARGS))["error"]["code"] == "AUTH_EXPIRED_OR_REVOKED"
        assert (await ctx.call("beta", args=ARGS))["data"]["coverage"]["from_cache"]
        await ctx.connect("alpha")
        assert not (await ctx.call("alpha", args=ARGS))["data"]["coverage"]["from_cache"]
        assert ctx.provider.calls["list_liked_videos"] == 3


async def test_foreign_playlist_returns_no_account_data(tmp_path):
    async with account_app(tmp_path) as ctx:
        await ctx.connect("beta")
        result = await ctx.call(
            "beta",
            args={
                "source": "playlist_items",
                "period": PERIOD,
                "playlist_id": "PLSYN_set_a_0",
            },
        )
        assert not result["ok"] and not result.get("data")
        assert result["error"]["code"] == "NOT_FOUND_OR_UNAVAILABLE"
        assert "A-ONLY" not in json.dumps(result)
        assert ctx.provider.calls["get_videos"] == 0


async def test_isolation_oracle_detects_unscoped_cache_mutation(tmp_path, monkeypatch):
    async with account_app(tmp_path) as ctx:
        await ctx.connect("alpha")
        await ctx.connect("beta")
        a = await ctx.call("alpha", args=ARGS)
        original_get = CacheStore.get

        def unscoped_get(cache, kind, key):
            # Intentional test-local mutant: read A's row regardless of caller.
            with session_scope(ctx.engine) as db:
                owner = Principal(ctx.issuer.issuer, "alpha")
                return original_get(
                    CacheStore(ScopedSession(db, owner)),
                    kind,
                    key.replace("user_beta/", "user_alpha/"),
                )

        monkeypatch.setattr(CacheStore, "get", unscoped_get)
        b = await ctx.call("beta", args=ARGS)
        assert b["ok"] and b["data"]["coverage"]["from_cache"]
        with pytest.raises(AssertionError):
            assert_isolated(a, b)
