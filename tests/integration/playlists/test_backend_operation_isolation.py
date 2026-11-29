"""Real backend principal checks; full MCP proposal isolation remains separate."""

import pytest
from tests.support.playlist_acceptance import write_world

from yt_intel.common import AppError, Principal

pytestmark = pytest.mark.security


async def test_foreign_executor_snapshot_and_operation_status_fail_without_writes(tmp_path):
    with write_world(tmp_path) as world:
        other = Principal(world.principal.issuer, "FAKE_beta")
        with pytest.raises(AppError) as exc:
            await world.executor.execute(other, world.snapshot)
        assert exc.value.code == "FORBIDDEN" and world.provider.log == []
        status = await world.executor.execute(world.principal, world.snapshot)
        boundary = len(world.provider.log)
        with pytest.raises(AppError):
            world.repo.get_status(other, status.operation_id)
        with pytest.raises(AppError):
            await world.executor.resume(other, status.operation_id)
        assert len(world.provider.log) == boundary


async def test_terminal_operation_reconciliation_and_resume_are_refused(tmp_path):
    with write_world(tmp_path) as world:
        status = await world.executor.execute(world.principal, world.snapshot)
        boundary = len(world.provider.log)
        with pytest.raises(AppError):
            await world.reconciler.reconcile(world.principal, status.operation_id)
        with pytest.raises(AppError):
            await world.executor.resume(world.principal, status.operation_id)
        assert len(world.provider.log) == boundary
