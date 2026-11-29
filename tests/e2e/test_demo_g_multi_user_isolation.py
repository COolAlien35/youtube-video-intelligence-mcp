import asyncio
import threading

import pytest
from tests.support.playlist_acceptance import PROPOSALS_PENDING, write_world

from yt_intel.common import AppError, Principal
from yt_intel.quota import QuotaPlan

pytestmark = [pytest.mark.demo, pytest.mark.e2e, pytest.mark.security]


async def test_concurrent_principals_cannot_exceed_the_shared_common_cap(tmp_path):
    with write_world(tmp_path) as world:
        barrier = threading.Barrier(2)
        planner = world.executor._planner

        def reserve(subject):
            barrier.wait(timeout=10)
            try:
                return planner.reserve(Principal("FAKE_shared_issuer", subject), QuotaPlan(1200))
            except AppError as error:
                return error

        results = await asyncio.gather(
            asyncio.to_thread(reserve, "FAKE_alpha"),
            asyncio.to_thread(reserve, "FAKE_beta"),
        )
        try:
            assert sum(isinstance(result, AppError) for result in results) == 1
            snapshot = planner._service.remaining()
            assert snapshot.common_used == 1200
            assert snapshot.common_used <= world.settings.quota_common_daily_cap
            assert [r.code for r in results if isinstance(r, AppError)] == ["QUOTA_EXCEEDED"]
        finally:
            for result in results:
                if not isinstance(result, AppError):
                    result.release()


@PROPOSALS_PENDING
async def test_concurrent_real_mcp_accounts_proposals_approvals_and_deletion(proposal_flow):
    flow = proposal_flow
    a, b = await asyncio.gather(flow.run_as(flow.principal), flow.run_as(flow.other_principal))
    flow.assert_no_cross_user_reads_or_cache_hits(a, b)
    await flow.assert_foreign_handles_denied()
    await flow.assert_deleting_b_preserves_a()
