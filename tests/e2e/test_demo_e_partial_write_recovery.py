"""Demo E backend fault matrix; MCP operation-status acceptance stays blocked."""

import pytest
from tests.support.playlist_acceptance import PROPOSALS_PENDING, write_world

from yt_intel.common import AppError
from yt_intel.operations.models import OperationState, ReconciliationAmbiguousError
from yt_intel.provider.write import Fault

pytestmark = [pytest.mark.demo, pytest.mark.e2e]
WRITES = {"create_playlist", "insert_playlist_item"}
READS = {"find_playlists", "list_playlist_items"}


@pytest.mark.parametrize(
    "op,at,kind",
    [
        ("insert_playlist_item", 2, "timeout_after_success"),
        ("insert_playlist_item", 2, "timeout_before_effect"),
        ("create_playlist", 1, "timeout_after_success"),
        ("insert_playlist_item", 2, "permanent_error"),
        ("insert_playlist_item", 2, "quota_exceeded"),
        ("insert_playlist_item", 2, "invalid_grant"),
    ],
)
async def test_real_backend_faults_reconcile_before_continuation(tmp_path, op, at, kind):
    with write_world(tmp_path, faults=(Fault(op=op, at=at, kind=kind),)) as world:
        with pytest.raises(AppError):
            await world.executor.execute(world.principal, world.snapshot)
        status = world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id)
        assert status is not None
        assert world.provider.inner.calls[op] == at  # no blind retry on failure
        boundary = len(world.provider.log)
        if status.state != OperationState.FAILED:
            await world.reconciler.reconcile(world.principal, status.operation_id)
            assert any(name in READS for name, _ in world.provider.log[boundary:])
            after_read = world.repo.get_status(world.principal, status.operation_id)
            if after_read.state == OperationState.RECONCILIATION:
                await world.executor.resume(world.principal, status.operation_id)
            after = world.provider.log[boundary:]
            first_write = next(
                (i for i, (name, _) in enumerate(after) if name in WRITES), len(after)
            )
            assert any(name in READS for name, _ in after[:first_write])
        final = world.repo.get_status(world.principal, status.operation_id)
        assert final.state in {
            OperationState.COMPLETED,
            OperationState.PARTIALLY_COMPLETED,
            OperationState.FAILED,
        }
        if kind.startswith("timeout"):
            assert final.state == OperationState.COMPLETED
        if kind == "invalid_grant":
            assert final.state == OperationState.FAILED
        if final.target_playlist_id:
            items = await world.provider.list_playlist_items(
                world.principal, final.target_playlist_id
            )
            ids = [item.video_id for item in items]
            assert len(ids) == len(set(ids))
            assert all(item.video_id in world.snapshot.video_ids for item in items)
            assert len(items) <= len(world.snapshot.video_ids)


async def test_ambiguous_creation_stops_without_another_write(tmp_path):
    fault = Fault(op="create_playlist", kind="timeout_after_success")
    with write_world(tmp_path, faults=(fault,)) as world:
        with pytest.raises(AppError):
            await world.executor.execute(world.principal, world.snapshot)
        status = world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id)
        # Simulate a separate actor creating an indistinguishable owned playlist.
        await world.provider.create_playlist(
            world.principal,
            title=world.snapshot.title,
            description=world.snapshot.description,
            privacy=world.snapshot.privacy,
        )
        boundary = len(world.provider.log)
        with pytest.raises(ReconciliationAmbiguousError):
            await world.reconciler.reconcile(world.principal, status.operation_id)
        assert not any(name in WRITES for name, _ in world.provider.log[boundary:])
        assert (
            world.repo.get_status(world.principal, status.operation_id).target_playlist_id is None
        )


@PROPOSALS_PENDING
async def test_real_mcp_operation_status_discloses_recovered_and_partial_counts():
    pytest.fail("#126: bind B's actual proposal/confirm/operation_status MCP harness")
