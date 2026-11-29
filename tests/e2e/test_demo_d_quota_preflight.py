import logging

import pytest
from tests.support.account_mcp import account_app
from tests.support.playlist_acceptance import write_world

from yt_intel.common import AppError, Principal
from yt_intel.quota import QuotaPlan

pytestmark = [pytest.mark.demo, pytest.mark.e2e]


@pytest.mark.parametrize("bucket", ["common", "search"])
async def test_real_mcp_discovery_rejects_before_every_provider_call(tmp_path, caplog, bucket):
    async with account_app(tmp_path) as ctx:
        logging.getLogger().addHandler(caplog.handler)
        principal = Principal(ctx.issuer.issuer, "alpha")
        plan = (
            QuotaPlan(ctx.settings.quota_common_daily_cap, 0)
            if bucket == "common"
            else QuotaPlan(0, ctx.settings.quota_search_daily_cap)
        )
        hold = ctx.service.planner.reserve(principal, plan)
        try:
            result = await ctx.call("alpha", "similar_videos", {"seed": "SYNV_000000"})
            assert result["error"]["code"] == "QUOTA_EXCEEDED"
            assert not ctx.app.state.similar_videos.provider.calls
            assert not ctx.app.state.similar_channels.provider.calls
            assert not ctx.provider.calls
            assert any(
                record.getMessage() == "quota_preflight_rejected" for record in caplog.records
            )
        finally:
            hold.release()


async def test_write_cost_is_reserved_before_channel_or_write_calls(tmp_path, caplog):
    with write_world(tmp_path) as world:
        hold = world.executor._planner.reserve(world.principal, QuotaPlan(2000))
        try:
            with pytest.raises(AppError) as exc:
                await world.executor.execute(world.principal, world.snapshot)
            assert exc.value.code == "QUOTA_EXCEEDED" and world.provider.log == []
            assert any(
                record.getMessage() == "quota_preflight_rejected" for record in caplog.records
            )
        finally:
            hold.release()
