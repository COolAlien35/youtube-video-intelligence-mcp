"""Issue #117: enforce the same authorization/purge on the shared loader path."""

import pytest
from sqlalchemy import select
from tests.support.account_mcp import PERIOD, ROOT, account_app

from yt_intel.account.loader import AccountSignalsLoader
from yt_intel.account.types import SignalKind
from yt_intel.cache.store import CacheStore
from yt_intel.common import Principal
from yt_intel.provider.account_fixture import FixtureAccountProvider
from yt_intel.quota import PrincipalLimiter, QuotaPlanner, QuotaService
from yt_intel.storage import session_scope
from yt_intel.storage.models import CacheEntryRecord
from yt_intel.storage.scoped import ScopedSession

pytestmark = pytest.mark.security
ARGS = {"source": "liked_videos", "period": PERIOD}


def loader_factory(engine, settings):
    class PrincipalSessionLoader:
        async def load(self, principal, want, **kwargs):
            # Dispatch storage sessions only; all data/logic uses A's real loader.
            provider = FixtureAccountProvider({principal.key: "set_a"}, ROOT / "account")
            with session_scope(engine) as db:
                loader = AccountSignalsLoader(
                    provider,
                    CacheStore(ScopedSession(db, principal)),
                    QuotaPlanner(QuotaService(engine, settings)),
                    PrincipalLimiter(engine, settings),
                    settings,
                )
                return await loader.load(principal, want, **kwargs)

    return PrincipalSessionLoader()


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="#117: shared-loader coverage/authorization integration is missing",
)
async def test_shared_loader_rejects_unconnected_principal(tmp_path):
    async with account_app(tmp_path, shared_loader_factory=loader_factory) as ctx:
        result = await ctx.call("alpha", args=ARGS, require_envelope=False)
    # Assert outside the AnyIO lifespan so xfail reports the actual assertion.
    assert result.get("ok") is False and result["error"]["code"] == "AUTH_EXPIRED_OR_REVOKED"


@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="#117: disconnect omits account_* cache categories"
)
async def test_disconnect_purges_shared_loader_account_rows(tmp_path):
    async with account_app(tmp_path, shared_loader_factory=loader_factory) as ctx:
        await ctx.connect("alpha")
        owner = Principal(ctx.issuer.issuer, "alpha")
        # Populate via A's real loader, then exercise the actual disconnect tool.
        # This isolates purge from the separate FR-4 coverage adapter failure.
        signals = await loader_factory(ctx.engine, ctx.settings).load(
            owner,
            frozenset({SignalKind.LIKED_VIDEOS}),
        )
        assert signals.liked_videos.items
        with session_scope(ctx.engine) as db:
            before = list(
                db.scalars(
                    select(CacheEntryRecord).where(
                        CacheEntryRecord.principal_key == owner.key,
                    )
                )
            )
            assert any(row.category == "account_liked" for row in before)
        assert (await ctx.call("alpha", "disconnect_google", {"account_ref": "user_alpha"}))["ok"]
        with session_scope(ctx.engine) as db:
            remaining = list(
                db.scalars(
                    select(CacheEntryRecord.id).where(
                        CacheEntryRecord.principal_key == owner.key,
                    )
                )
            )
    assert remaining == []
