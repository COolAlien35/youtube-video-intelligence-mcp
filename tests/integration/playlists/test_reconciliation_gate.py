"""A partial operation must not resume writes until a reconciliation read."""

import pytest
from tests.support.playlist_acceptance import write_world

from yt_intel.common import AppError
from yt_intel.provider.write import Fault


@pytest.mark.regression
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="#134: partial state currently resumes writes before reconciliation",
)
async def test_partial_write_requires_reconciliation_before_resume(tmp_path):
    with write_world(
        tmp_path, faults=(Fault(op="insert_playlist_item", at=2, kind="permanent_error"),)
    ) as world:
        with pytest.raises(AppError):
            await world.executor.execute(world.principal, world.snapshot)
        status = world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id)
        boundary = len(world.provider.log)
        rejected = False
        try:
            await world.executor.resume(world.principal, status.operation_id)
        except AppError:
            rejected = True
        assert rejected
        assert not any(
            name in {"create_playlist", "insert_playlist_item"}
            for name, _ in world.provider.log[boundary:]
        )
