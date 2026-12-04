"""Edge-case unit tests for Reconciler state mapping and terminal-operation guards."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.operations.models import (
    ItemOutcome,
    OperationItemStatus,
    OperationState,
    OperationStatus,
    ReconciliationOutcome,
)
from yt_intel.operations.reconciler import Reconciler, _mapped_state
from yt_intel.operations.repo import OperationRepo
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot, ProposalState
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import OperationRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def _status(
    items: tuple[OperationItemStatus, ...],
    *,
    target_playlist_id: str | None = "PL_1",
) -> OperationStatus:
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    return OperationStatus(
        operation_id="op_1",
        proposal_id="prop_1",
        state=OperationState.RECONCILIATION,
        target_playlist_id=target_playlist_id,
        channel_id="UC_alice",
        planned_units=150,
        committed_units=100,
        resume_count=0,
        error_code=None,
        items=items,
        created_at=now,
        updated_at=now,
        completed_at=None,
    )


def test_reconciler_requires_settings_instance_and_maps_states(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "data"))
    init_db(engine)
    provider = FixtureWritePlaylistProvider()

    with pytest.raises(TypeError, match="Settings"):
        Reconciler(engine=engine, settings={"bad": True}, provider=provider)

    partial = _status(
        (
            OperationItemStatus(0, "SYNV_000001", ItemOutcome.INSERTED, "pi_1", None, 1),
            OperationItemStatus(1, "SYNV_000002", ItemOutcome.FAILED, None, "FAILED", 1),
        )
    )
    assert _mapped_state(partial) == (
        ReconciliationOutcome.PARTIAL,
        OperationState.PARTIALLY_COMPLETED,
    )

    all_failed = _status(
        (OperationItemStatus(0, "SYNV_000001", ItemOutcome.FAILED, None, "FAILED", 1),),
        target_playlist_id=None,
    )
    assert _mapped_state(all_failed) == (ReconciliationOutcome.FAILED, OperationState.FAILED)

    uncertain = _status(
        (OperationItemStatus(0, "SYNV_000001", ItemOutcome.UNCERTAIN, None, None, 1),)
    )
    assert _mapped_state(uncertain) == (
        ReconciliationOutcome.CAN_RESUME,
        OperationState.OUTCOME_UNCERTAIN,
    )

    no_playlist = _status(
        (OperationItemStatus(0, "SYNV_000001", ItemOutcome.INSERTED, "pi_1", None, 1),),
        target_playlist_id=None,
    )
    assert _mapped_state(no_playlist) == (
        ReconciliationOutcome.CAN_RESUME,
        OperationState.RECONCILIATION,
    )
    engine.dispose()


async def test_reconcile_rejects_terminal_operation(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    engine = get_engine(settings)
    init_db(engine)
    principal = Principal("https://issuer.example", "alice")
    snapshot = ProposalSnapshot(
        title="Optics Mix",
        description="Curated optics",
        privacy="private",
        video_ids=("SYNV_000001",),
        constraints=PlaylistConstraints(topic="optics", max_total_seconds=3600),
        channel_id="UC_alice",
        google_sub="alice",
    )
    prop_repo = ProposalRepo(engine)
    prop = prop_repo.create_draft(principal, snapshot)
    prop_repo.transition(
        principal,
        prop.proposal_id,
        expected=ProposalState.PROPOSED,
        to=ProposalState.APPROVED,
    )

    op_repo = OperationRepo(engine)
    with session_scope(engine) as session:
        session.add(
            OperationRecord(
                operation_id="op_terminal",
                principal_key=principal.key,
                proposal_id=prop.proposal_id,
                state=OperationState.FAILED.value,
                snapshot_json="{}",
                snapshot_digest=prop.digest,
                channel_id="UC_alice",
                google_sub="alice",
                planned_units=100,
                completed_at=datetime.now(UTC),
            )
        )

    reconciler = Reconciler(
        engine=engine,
        settings=settings,
        provider=FixtureWritePlaylistProvider(),
        repo=op_repo,
    )
    with pytest.raises(AppError) as exc_info:
        await reconciler.reconcile(principal, "op_terminal")
    assert exc_info.value.code == ErrorCode.INVALID_INPUT
    engine.dispose()
