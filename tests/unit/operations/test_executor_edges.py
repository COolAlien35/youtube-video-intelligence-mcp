"""Unit tests for PlaylistExecutor validation, scope, transition, and rollup edges."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.operations.executor import PlaylistExecutor, _rollup
from yt_intel.operations.models import (
    ApprovedSnapshotCopy,
    ItemOutcome,
    OperationItemStatus,
    OperationState,
    OperationStatus,
)
from yt_intel.operations.repo import OperationRepo
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import PrincipalLimiter, QuotaPlanner, QuotaService
from yt_intel.security.token_source import ReauthorizationRequiredError, ReauthReason
from yt_intel.storage import get_engine, init_db

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


class _FailingTokens:
    def __init__(self, reason: ReauthReason) -> None:
        self.reason = reason

    def access_token(self, principal: Principal, *, required_scopes: tuple[str, ...] = ()) -> str:
        raise ReauthorizationRequiredError(reason=self.reason)


class _FailingProposals:
    def transition(self, principal: Principal, proposal_id: str, *, expected: str, to: str) -> None:
        raise RuntimeError("transition boom")


def test_executor_requires_settings_shape_scope_and_transition_guards(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "exec")
    engine = get_engine(settings)
    init_db(engine)
    provider = FixtureWritePlaylistProvider()
    planner = QuotaPlanner(QuotaService(engine, settings))
    limiter = PrincipalLimiter(engine, settings)

    with pytest.raises(TypeError, match="Settings"):
        PlaylistExecutor(
            engine=engine,
            settings="bad-settings",
            provider=provider,
            token_source=_FailingTokens("not_connected"),
            planner=planner,
            limiter=limiter,
        )

    executor = PlaylistExecutor(
        engine=engine,
        settings=settings,
        provider=provider,
        token_source=_FailingTokens("invalid_grant"),
        planner=planner,
        limiter=limiter,
        proposals=_FailingProposals(),  # type: ignore[arg-type]
    )
    principal = Principal("https://issuer.example", "alice")

    # Non-insufficient_scope ReauthorizationRequiredError propagates directly
    with pytest.raises(ReauthorizationRequiredError):
        executor._require_write_scope(principal)

    # Shape check rejects > max_playlist_items
    oversized = ApprovedSnapshotCopy(
        proposal_id="p1",
        principal=principal,
        google_sub="gsub",
        channel_id="UC1",
        title="List",
        description="desc",
        privacy="private",
        video_ids=tuple(f"VID{i:08d}" for i in range(settings.max_playlist_items + 1)),
        digest="d" * 64,
    )
    with pytest.raises(AppError) as shape_err:
        executor._validate_shape(oversized)
    assert shape_err.value.code is ErrorCode.INVALID_INPUT

    # _transition suppresses exceptions when best_effort=True, propagates when False
    executor._transition(principal, "p1", expected="Approved", to="Creating", best_effort=True)
    with pytest.raises(RuntimeError, match="transition boom"):
        executor._transition(principal, "p1", expected="Approved", to="Creating", best_effort=False)


async def test_executor_resume_rejects_mismatched_channel_and_rollup_states(
    tmp_path: Path,
) -> None:
    real_settings = Settings(_env_file=None, data_dir=tmp_path / "exec2")
    patched_settings = real_settings.model_copy(
        update={
            "playlist_writes_enabled": True,
            "pol_04_open": True,
            "pol_05_open": True,
            "pol_08_open": True,
        }
    )
    engine = get_engine(real_settings)
    init_db(engine)
    principal = Principal("https://issuer.example", "alice")
    proposal_repo = ProposalRepo(engine)
    op_repo = OperationRepo(engine)

    snap = ProposalSnapshot(
        title="Python",
        description="Desc",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        constraints=PlaylistConstraints(max_total_seconds=600),
        channel_id="UC_ORIG",
        google_sub="gsub-1",
    )
    prop = proposal_repo.create_draft(principal, snap)
    spec = ApprovedSnapshotCopy(
        proposal_id=prop.proposal_id,
        principal=principal,
        google_sub="gsub-1",
        channel_id="UC_ORIG",
        title="Python",
        description="Desc",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        digest=prop.digest,
    )
    op = op_repo.create(principal, spec, planned_units=100)
    op_repo.update_operation(
        principal,
        op.operation_id,
        state=OperationState.RECONCILIATION,
        target_playlist_id="PL_ORIG",
        playlist_id_set=True,
    )

    class _WrongChannelProvider(FixtureWritePlaylistProvider):
        async def get_my_channel(self, p: Principal) -> SimpleNamespace:  # type: ignore[override]
            return SimpleNamespace(channel_id="UC_OTHER")

    class _GoodToken:
        def access_token(self, p: Principal, *, required_scopes: tuple[str, ...] = ()) -> str:
            return "tok"

    executor = PlaylistExecutor(
        engine=engine,
        settings=patched_settings,
        provider=_WrongChannelProvider(),
        token_source=_GoodToken(),
        planner=QuotaPlanner(QuotaService(engine, real_settings)),
        limiter=PrincipalLimiter(engine, real_settings),
        repo=op_repo,
    )

    with pytest.raises(AppError) as ch_err:
        await executor.resume(principal, op.operation_id)
    assert ch_err.value.code is ErrorCode.FORBIDDEN

    # When all items are already inserted during RECONCILIATION, resume completes with 0 writes
    op_repo.record_outcome(
        principal,
        op.operation_id,
        position=0,
        outcome=ItemOutcome.INSERTED,
        external_item_id="PLI_0",
        set_external_item_id=True,
    )
    done = await executor.resume(principal, op.operation_id)
    assert done.state is OperationState.COMPLETED

    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def _op_with(outcome: ItemOutcome, playlist_id: str | None) -> OperationStatus:
        return OperationStatus(
            operation_id="op1",
            proposal_id="p1",
            state=OperationState.CREATING,
            target_playlist_id=playlist_id,
            channel_id="UC1",
            planned_units=100,
            committed_units=0,
            resume_count=0,
            error_code=None,
            created_at=now,
            updated_at=now,
            completed_at=None,
            items=(OperationItemStatus(0, "dQw4w9WgXcQ", outcome, None, None, 1),),
        )

    assert _rollup(_op_with(ItemOutcome.UNCERTAIN, "PL1")) is OperationState.OUTCOME_UNCERTAIN
    assert _rollup(_op_with(ItemOutcome.PENDING, None)) is OperationState.CREATING
    assert _rollup(_op_with(ItemOutcome.FAILED, None)) is OperationState.FAILED
