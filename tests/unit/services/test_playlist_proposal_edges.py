"""Unit tests for PlaylistProposalService, PlaylistConfirmService, and get_or_resume_operation."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import update
from tests.support.proposal_flow import ProposalFlowAdapter

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.common.errors import ApprovalInvalidError, ConstraintViolationError
from yt_intel.operations.models import ItemOutcome, OperationState
from yt_intel.proposals import ProposalState
from yt_intel.services.playlist_proposal import (
    ConfirmRejected,
    OperationStatusOut,
    ProposalRequest,
    get_or_resume_operation,
)
from yt_intel.storage import session_scope
from yt_intel.storage.models import OperationItemRecord, OperationRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


async def test_propose_blank_topic_seed_video_and_confirm_reject(tmp_path: Path) -> None:
    adapter = ProposalFlowAdapter(tmp_path)
    try:
        await adapter.ensure_connected(adapter.principal.subject)

        with pytest.raises(ConstraintViolationError):
            await adapter.proposal_service.propose(
                adapter.principal,
                ProposalRequest(topic="   ", max_total_seconds=600),
            )

        seed_id = next(iter(adapter.read_provider.videos))
        preview = await adapter.proposal_service.propose(
            adapter.principal,
            ProposalRequest(
                topic="python",
                max_total_seconds=3600,
                seed=seed_id,
                max_items=5,
            ),
        )
        assert preview.state == ProposalState.PROPOSED.value
        assert preview.videos
        assert all(video.video_id != seed_id for video in preview.videos)

        with pytest.raises(ApprovalInvalidError):
            await adapter.confirm_service.round_two(
                adapter.principal,
                preview.proposal_id,
                decision="approve",
                handle=None,
                request_id="req-missing-handle",
            )

        rejected = await adapter.confirm_service.round_two(
            adapter.principal,
            preview.proposal_id,
            decision="reject",
            request_id="req-reject",
        )
        assert isinstance(rejected, ConfirmRejected)
        assert rejected.state == ProposalState.REJECTED.value
        stored = adapter.repo.get(adapter.principal, preview.proposal_id)
        assert stored.state is ProposalState.REJECTED
    finally:
        adapter.close()


async def test_get_or_resume_operation_reconciles_partial_and_guards_none(tmp_path: Path) -> None:
    adapter = ProposalFlowAdapter(tmp_path)
    try:
        await adapter.ensure_connected(adapter.principal.subject)

        class _NoneRepo:
            def get_status(self, p: Principal, op_id: str) -> None:
                return None

        with pytest.raises(AppError) as missing_err:
            await get_or_resume_operation(
                adapter.principal,
                "op-none",
                resume=False,
                op_repo=_NoneRepo(),  # type: ignore[arg-type]
                reconciler=adapter.reconciler,
                executor=adapter.executor,
            )
        assert missing_err.value.code is ErrorCode.NOT_FOUND_OR_UNAVAILABLE

        preview = await adapter.proposal_service.propose(
            adapter.principal,
            ProposalRequest(topic="python", max_total_seconds=3600, max_items=3),
        )
        handle = adapter.repo.issue_approval(
            adapter.principal, preview.proposal_id, request_id="req-issue"
        ).handle
        op_out = await adapter.confirm_service.round_two(
            adapter.principal,
            preview.proposal_id,
            decision="approve",
            handle=handle,
            request_id="req-confirm",
        )
        assert isinstance(op_out, OperationStatusOut)

        raw_provider = adapter.write_provider.inner
        raw_provider._items[adapter.principal.key] = raw_provider._principal_items(
            adapter.principal.key
        )[1:]

        with session_scope(adapter.engine) as session:
            session.execute(
                update(OperationRecord)
                .where(OperationRecord.operation_id == op_out.operation_id)
                .values(state=OperationState.PARTIALLY_COMPLETED.value, completed_at=None)
            )
            session.execute(
                update(OperationItemRecord)
                .where(
                    OperationItemRecord.operation_id == op_out.operation_id,
                    OperationItemRecord.position == 0,
                )
                .values(outcome=ItemOutcome.PENDING.value, external_item_id=None)
            )

        resumed = await get_or_resume_operation(
            adapter.principal,
            op_out.operation_id,
            resume=True,
            op_repo=adapter.op_repo,
            reconciler=adapter.reconciler,
            executor=adapter.executor,
        )
        assert resumed.state == OperationState.COMPLETED.value
    finally:
        adapter.close()
