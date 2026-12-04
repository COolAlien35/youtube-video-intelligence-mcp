"""Unit tests for OperationRepo, operations.models, and Reconciler defensive edges."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import update

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.operations.models import (
    ApprovedSnapshotCopy,
    ItemOutcome,
    OperationItemStatus,
    OperationState,
    OperationStatus,
    ReconciliationOutcome,
    parse_snapshot,
    per_workflow_common_cap,
)
from yt_intel.operations.reconciler import OutcomeUncertainError, Reconciler, _mapped_state
from yt_intel.operations.repo import OperationRepo, _aware
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import OperationRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_models_parse_snapshot_and_aware_datetime_edges() -> None:
    naive = datetime(2026, 12, 1, 10, 0)
    assert _aware(naive).tzinfo is UTC

    with pytest.raises(ValueError, match="daily_common_cap"):
        per_workflow_common_cap(0)

    for bad in ("{not-json", "[]", '{"video_ids": "nope"}', '{"video_ids": []}'):
        with pytest.raises(ValueError):
            parse_snapshot(bad)


def test_operation_repo_validation_and_mutation_guards(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "op_repo"))
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    bob = Principal("https://issuer.example", "bob")
    proposal_repo = ProposalRepo(engine)
    op_repo = OperationRepo(engine)

    snap = ProposalSnapshot(
        title="Study",
        description="Notes",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        constraints=PlaylistConstraints(max_total_seconds=600),
        channel_id="UC_ALICE",
        google_sub="gsub-a",
    )
    prop = proposal_repo.create_draft(alice, snap)

    valid_spec = ApprovedSnapshotCopy(
        proposal_id=prop.proposal_id,
        principal=alice,
        google_sub="gsub-a",
        channel_id="UC_ALICE",
        title="Study",
        description="Notes",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        digest=prop.digest,
    )

    # Wrong planned_units rejected
    with pytest.raises(AppError) as bad_units:
        op_repo.create(alice, valid_spec, planned_units=999)
    assert bad_units.value.code is ErrorCode.INVALID_INPUT

    # Foreign caller rejected
    foreign_spec = ApprovedSnapshotCopy(
        proposal_id=prop.proposal_id,
        principal=bob,
        google_sub="gsub-a",
        channel_id="UC_ALICE",
        title="Study",
        description="Notes",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        digest=prop.digest,
    )
    with pytest.raises(AppError) as foreign_err:
        op_repo.create(bob, foreign_spec, planned_units=100)
    assert foreign_err.value.code is ErrorCode.FORBIDDEN

    # Empty snapshot fields and duplicate video IDs rejected
    invalid_specs = [
        ApprovedSnapshotCopy(
            " ", alice, "g", "UC1", "T", "", "private", ("dQw4w9WgXcQ",), "d" * 64
        ),
        ApprovedSnapshotCopy(
            prop.proposal_id, alice, "g", " ", "T", "", "private", ("dQw4w9WgXcQ",), "d" * 64
        ),
        ApprovedSnapshotCopy(
            prop.proposal_id, alice, " ", "UC1", "T", "", "private", ("dQw4w9WgXcQ",), "d" * 64
        ),
        ApprovedSnapshotCopy(
            prop.proposal_id,
            alice,
            "g",
            "UC1",
            "T",
            "",
            "private",
            ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            "d" * 64,
        ),
    ]
    for bad in invalid_specs:
        with pytest.raises(AppError) as inv_err:
            op_repo.create(alice, bad, planned_units=50 + 50 * len(bad.video_ids))
        assert inv_err.value.code is ErrorCode.INVALID_INPUT

    op = op_repo.create(alice, valid_spec, planned_units=100)
    with pytest.raises(AppError):
        op_repo.journal_intent(alice, op.operation_id, position=99)
    with pytest.raises(AppError):
        op_repo.record_outcome(alice, op.operation_id, position=0, outcome=ItemOutcome.INSERTING)
    with pytest.raises(AppError):
        op_repo.update_operation(alice, op.operation_id, committed_units=-1)
    with pytest.raises(AppError):
        op_repo.update_operation(alice, op.operation_id, resume_count=-1)

    op_repo.record_outcome(
        alice,
        op.operation_id,
        position=0,
        outcome=ItemOutcome.INSERTED,
        external_item_id="PLI0",
        set_external_item_id=True,
    )
    with pytest.raises(AppError):
        op_repo.journal_intent(alice, op.operation_id, position=0)

    # Corrupt stored JSON -> STALE_APPROVAL on load_snapshot
    with session_scope(engine) as session:
        session.execute(
            update(OperationRecord)
            .where(OperationRecord.operation_id == op.operation_id)
            .values(snapshot_json="{corrupt")
        )
    with pytest.raises(AppError) as corrupt_err:
        op_repo.load_snapshot(alice, op.operation_id)
    assert corrupt_err.value.code is ErrorCode.STALE_APPROVAL

    # Purge terminal completed operations older than future cutoff
    op_repo.update_operation(
        alice, op.operation_id, state=OperationState.COMPLETED, mark_completed=True
    )
    purged = op_repo.purge_terminal(alice, older_than=datetime.now(UTC) + timedelta(minutes=1))
    assert purged == 1


def test_reconciler_completed_mapping_and_no_playlist_inserted_guard(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "rec")
    engine = get_engine(settings)
    init_db(engine)
    reconciler = Reconciler(
        engine=engine,
        settings=settings,
        provider=FixtureWritePlaylistProvider(),
        repo=OperationRepo(engine),
    )
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    completed_status = OperationStatus(
        operation_id="op-done",
        proposal_id="p-done",
        state=OperationState.RECONCILIATION,
        target_playlist_id="PL_DONE",
        channel_id="UC1",
        planned_units=100,
        committed_units=100,
        resume_count=0,
        error_code=None,
        created_at=now,
        updated_at=now,
        completed_at=None,
        items=(OperationItemStatus(0, "dQw4w9WgXcQ", ItemOutcome.INSERTED, "PLI0", None, 1),),
    )
    outcome, state = _mapped_state(completed_status)
    assert outcome is ReconciliationOutcome.COMPLETED
    assert state is OperationState.COMPLETED

    impossible_status = OperationStatus(
        operation_id="op-bad",
        proposal_id="p-bad",
        state=OperationState.OUTCOME_UNCERTAIN,
        target_playlist_id=None,
        channel_id="UC1",
        planned_units=100,
        committed_units=0,
        resume_count=0,
        error_code=None,
        created_at=now,
        updated_at=now,
        completed_at=None,
        items=(OperationItemStatus(0, "dQw4w9WgXcQ", ItemOutcome.INSERTED, "PLI0", None, 1),),
    )
    with pytest.raises(OutcomeUncertainError):
        reconciler._no_playlist(Principal("https://issuer.example", "alice"), impossible_status)
