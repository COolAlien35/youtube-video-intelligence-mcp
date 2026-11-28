"""Unit tests for the Phase 6 operation journal and idempotent migration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

from yt_intel.common import FakeClock, Principal
from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.config import Settings
from yt_intel.operations.migration import migrate_operations_tables
from yt_intel.operations.models import (
    ApprovedSnapshotCopy,
    ItemOutcome,
    OperationState,
    dump_snapshot,
)
from yt_intel.operations.repo import OperationRepo
from yt_intel.quota import QuotaService, WorkflowCost
from yt_intel.storage import ProposalRecord, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.engine import Engine

pytestmark = pytest.mark.unit

_CLOCK = datetime(2026, 11, 23, tzinfo=UTC)


def _engine(tmp_path: Path) -> tuple[Engine, FakeClock]:
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    engine = get_engine(settings)
    init_db(engine)
    return engine, FakeClock(_CLOCK)


def _principal(subject: str = "alice") -> Principal:
    return Principal(issuer="https://issuer.example", subject=subject)


def _snapshot(
    principal: Principal,
    *,
    proposal_id: str = "prop-1",
    digest: str = "digest-1",
    videos: tuple[str, ...] = ("vidA", "vidB"),
) -> ApprovedSnapshotCopy:
    return ApprovedSnapshotCopy(
        proposal_id=proposal_id,
        principal=principal,
        google_sub="gsub-alice",
        channel_id="UC_channel",
        title="Phase 6",
        description="Synthetic",
        privacy="private",
        video_ids=videos,
        digest=digest,
    )


def _seed(
    engine: Engine,
    principal: Principal,
    snapshot: ApprovedSnapshotCopy,
    *,
    expires_at: datetime | None = None,
) -> None:
    with session_scope(engine) as session:
        session.add(
            ProposalRecord(
                proposal_id=snapshot.proposal_id,
                principal_key=principal.key,
                account_ref=snapshot.google_sub,
                target_channel=snapshot.channel_id,
                title=snapshot.title,
                description=snapshot.description,
                visibility=snapshot.privacy,
                digest=snapshot.digest,
                expires_at=expires_at or datetime(2026, 11, 24, tzinfo=UTC),
            )
        )


def test_migrate_adds_phase6_columns_on_fresh_and_existing_databases(tmp_path: Path) -> None:
    """Fresh create_all and a pre-Phase-6 schema both end with the new columns."""
    fresh, _clock = _engine(tmp_path / "fresh")
    migrate_operations_tables(fresh)
    migrate_operations_tables(fresh)
    columns = {col["name"] for col in inspect(fresh).get_columns("operations")}
    item_columns = {col["name"] for col in inspect(fresh).get_columns("operation_items")}
    assert "snapshot_json" in columns
    assert "completed_at" in columns
    assert "attempts" in item_columns

    legacy = get_engine(Settings(_env_file=None, data_dir=tmp_path / "legacy" / "data"))
    with legacy.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE proposals (proposal_id VARCHAR(64) PRIMARY KEY)")
        conn.exec_driver_sql(
            """CREATE TABLE operations (
                operation_id VARCHAR(64) PRIMARY KEY,
                principal_key VARCHAR(255) NOT NULL,
                proposal_id VARCHAR(64) NOT NULL,
                target_playlist_id VARCHAR(128),
                state VARCHAR(32) NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                FOREIGN KEY(proposal_id) REFERENCES proposals(proposal_id)
            )"""
        )
        conn.exec_driver_sql(
            """CREATE TABLE operation_items (
                id INTEGER PRIMARY KEY,
                principal_key VARCHAR(255) NOT NULL,
                operation_id VARCHAR(64) NOT NULL,
                position INTEGER NOT NULL,
                video_id VARCHAR(32) NOT NULL,
                external_item_id VARCHAR(128),
                outcome VARCHAR(32) NOT NULL
            )"""
        )
        conn.exec_driver_sql("INSERT INTO proposals (proposal_id) VALUES ('prop-old')")
        conn.exec_driver_sql(
            """INSERT INTO operations (
                operation_id, principal_key, proposal_id, state, created_at, updated_at
            ) VALUES ('op-old', 'iss|alice', 'prop-old', 'creating', '2026-11-01', '2026-11-01')"""
        )
        conn.exec_driver_sql(
            """INSERT INTO operation_items (
                principal_key, operation_id, position, video_id, outcome
            ) VALUES ('iss|alice', 'op-old', 0, 'vidA', 'pending')"""
        )
    migrate_operations_tables(legacy)
    migrate_operations_tables(legacy)
    with legacy.connect() as conn:
        operation = conn.execute(
            text(
                "SELECT planned_units, snapshot_json, resume_count FROM operations "
                "WHERE operation_id = 'op-old'"
            )
        ).one()
        item = conn.execute(
            text("SELECT attempts FROM operation_items WHERE operation_id = 'op-old'")
        ).one()
    assert operation.planned_units == 0
    assert operation.snapshot_json == "{}"
    assert operation.resume_count == 0
    assert item.attempts == 0


def test_create_get_journal_and_rejects_duplicate_and_foreign_principal(tmp_path: Path) -> None:
    """Create persists pending items, isolates tenants, and rejects a second operation."""
    engine, clock = _engine(tmp_path)
    principal = _principal()
    other = _principal("bob")
    snapshot = _snapshot(principal)
    _seed(engine, principal, snapshot)
    repo = OperationRepo(engine, clock=clock)

    status = repo.create(principal, snapshot, planned_units=150, operation_id="op-1")
    assert status.state is OperationState.CREATING
    assert status.planned_units == 150
    assert status.committed_units == 0
    assert [item.outcome for item in status.items] == [ItemOutcome.PENDING, ItemOutcome.PENDING]
    assert repo.get_status(principal, "op-1").operation_id == "op-1"
    loaded = repo.load_snapshot(principal, "op-1")
    assert loaded.digest == snapshot.digest
    assert loaded.video_ids == ("vidA", "vidB")

    with pytest.raises(AppError) as missing:
        repo.get_status(other, "op-1")
    assert missing.value.code is ErrorCode.NOT_FOUND_OR_UNAVAILABLE

    with pytest.raises(AppError) as duplicate:
        repo.create(principal, snapshot, planned_units=150)
    assert duplicate.value.code is ErrorCode.INVALID_INPUT
    assert duplicate.value.details["operation_id"] == "op-1"

    _seed(engine, other, _snapshot(other, proposal_id="prop-bob", digest="digest-bob"))
    with pytest.raises(AppError) as foreign:
        repo.create(
            principal,
            _snapshot(other, proposal_id="prop-bob", digest="digest-bob"),
            planned_units=150,
        )
    assert foreign.value.code is ErrorCode.FORBIDDEN


def test_journal_outcome_update_purge_and_digest_guard(tmp_path: Path) -> None:
    """Intent, outcome, terminal purge, and snapshot digest mismatch behave as specified."""
    engine, clock = _engine(tmp_path)
    principal = _principal()
    snapshot = _snapshot(principal)
    _seed(engine, principal, snapshot)
    repo = OperationRepo(engine, clock=clock)
    created = repo.create(principal, snapshot, planned_units=150, operation_id="op-1")

    intent = repo.journal_intent(principal, created.operation_id, position=0)
    assert intent.outcome is ItemOutcome.INSERTING
    assert intent.attempts == 1
    again = repo.journal_intent(principal, created.operation_id, position=0)
    assert again.attempts == 1

    recorded = repo.record_outcome(
        principal,
        created.operation_id,
        position=0,
        outcome=ItemOutcome.INSERTED,
        external_item_id="PLI_1",
        set_external_item_id=True,
    )
    assert recorded.external_item_id == "PLI_1"

    updated = repo.update_operation(
        principal,
        created.operation_id,
        state=OperationState.FAILED,
        error_code="UPSTREAM_ERROR",
        error_code_set=True,
        committed_units=50,
        mark_completed=True,
    )
    assert updated.completed_at == _CLOCK
    assert updated.committed_units == 50
    with pytest.raises(AppError) as terminal:
        repo.journal_intent(principal, created.operation_id, position=1)
    assert terminal.value.code is ErrorCode.INVALID_INPUT

    open_snapshot = _snapshot(principal, proposal_id="prop-open", digest="digest-open")
    _seed(engine, principal, open_snapshot)
    kept = repo.create(principal, open_snapshot, planned_units=150, operation_id="op-open")
    assert kept.operation_id == "op-open"

    clock.advance(60)
    removed = repo.purge_terminal(principal, older_than=clock.now())
    assert removed == 1
    with pytest.raises(AppError):
        repo.get_status(principal, "op-1")
    assert repo.get_status(principal, "op-open").state is OperationState.CREATING

    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE operations SET snapshot_digest = 'tampered' WHERE operation_id = 'op-open'"
            )
        )
    with pytest.raises(AppError) as stale:
        repo.load_snapshot(principal, "op-open")
    assert stale.value.code is ErrorCode.STALE_APPROVAL


def test_create_rejects_missing_expired_and_edited_proposals(tmp_path: Path) -> None:
    """A write cannot start without a live proposal whose digest matches the snapshot."""
    engine, clock = _engine(tmp_path)
    principal = _principal()
    repo = OperationRepo(engine, clock=clock)
    snapshot = _snapshot(principal)
    with pytest.raises(AppError) as missing:
        repo.create(principal, snapshot, planned_units=150)
    assert missing.value.code is ErrorCode.NOT_FOUND_OR_UNAVAILABLE

    _seed(engine, principal, snapshot, expires_at=_CLOCK - timedelta(seconds=1))
    with pytest.raises(AppError) as expired:
        repo.create(principal, snapshot, planned_units=150)
    assert expired.value.code is ErrorCode.STALE_APPROVAL

    fresh = _snapshot(principal, proposal_id="prop-2", digest="digest-2")
    _seed(engine, principal, fresh)
    edited = ApprovedSnapshotCopy(
        proposal_id=fresh.proposal_id,
        principal=principal,
        google_sub=fresh.google_sub,
        channel_id=fresh.channel_id,
        title=fresh.title,
        description=fresh.description,
        privacy=fresh.privacy,
        video_ids=fresh.video_ids,
        digest="edited-digest",
    )
    with pytest.raises(AppError) as mismatch:
        repo.create(principal, edited, planned_units=150)
    assert mismatch.value.code is ErrorCode.STALE_APPROVAL
    assert dump_snapshot(fresh) != dump_snapshot(edited)


def test_create_releases_sqlite_before_quota_reserve(tmp_path: Path) -> None:
    """The operation transaction is closed before another connection reserves quota."""
    engine, clock = _engine(tmp_path)
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    principal = _principal()
    snapshot = _snapshot(principal)
    _seed(engine, principal, snapshot)
    repo = OperationRepo(engine, clock=clock)
    repo.create(principal, snapshot, planned_units=150, operation_id="op-lock")
    service = QuotaService(engine, settings, clock=clock)
    try:
        reservation = service.reserve(principal.key, "wf-lock", WorkflowCost(common_units=1))
    except OperationalError as exc:
        raise AssertionError("operation session still holds the SQLite write lock") from exc
    service.release(reservation)


def test_second_create_for_open_proposal_is_seeded_before_insert(tmp_path: Path) -> None:
    """Replace the awkward inline seed in the journal test with an explicit open proposal."""
    engine, clock = _engine(tmp_path)
    principal = _principal()
    open_snapshot = _snapshot(principal, proposal_id="prop-open", digest="digest-open")
    _seed(engine, principal, open_snapshot)
    status = OperationRepo(engine, clock=clock).create(
        principal, open_snapshot, planned_units=150, operation_id="op-open"
    )
    assert status.items[0].video_id == "vidA"
