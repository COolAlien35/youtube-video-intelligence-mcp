"""Principal-scoped operation journal.

Each method opens a short-lived ``session_scope`` and commits before returning.
Callers must not hold an operation transaction across quota, limiter, or
provider calls: SQLite WAL deadlocks when a write transaction overlaps
``engine.begin()``.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from yt_intel.common.clock import SystemClock
from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.operations.migration import migrate_operations_tables
from yt_intel.operations.models import (
    ItemOutcome,
    OperationItemStatus,
    OperationState,
    OperationStatus,
    dump_snapshot,
    estimate_write_units,
    parse_snapshot,
)
from yt_intel.storage.db import session_scope
from yt_intel.storage.models import OperationItemRecord, OperationRecord, ProposalRecord
from yt_intel.storage.scoped import ScopedSession

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from sqlalchemy.engine import Engine

    from yt_intel.common.clock import Clock
    from yt_intel.common.types import Principal
    from yt_intel.operations.models import ApprovedSnapshotCopy, ApprovedSnapshotSpec

_TERMINAL_STATES = frozenset({OperationState.COMPLETED.value, OperationState.FAILED.value})


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class OperationRepo:
    """Persist playlist-write operations and per-item outcomes."""

    def __init__(self, engine: Engine, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock: Clock = clock if clock is not None else SystemClock()
        migrate_operations_tables(engine)

    @contextmanager
    def _session(self, principal: Principal) -> Iterator[ScopedSession]:
        with session_scope(self._engine) as session:
            yield ScopedSession(session, principal)

    def create(
        self,
        principal: Principal,
        snapshot: ApprovedSnapshotSpec,
        *,
        planned_units: int,
        operation_id: str | None = None,
    ) -> OperationStatus:
        """Create an operation and one pending item per approved video.

        Rejects a second operation for the same proposal, a snapshot bound to
        another principal, an expired proposal, or a digest that does not match
        the stored proposal.
        """
        self._validate_snapshot(principal, snapshot)
        expected_units = estimate_write_units(len(snapshot.video_ids))
        if planned_units != expected_units:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "planned_units does not match the approved snapshot",
                details={"expected": expected_units, "planned_units": planned_units},
            )
        now = self._clock.now()
        new_id = operation_id if operation_id else uuid.uuid4().hex
        snapshot_json = dump_snapshot(snapshot)
        try:
            with self._session(principal) as scoped:
                proposal = scoped.raw_session.get(ProposalRecord, snapshot.proposal_id)
                if proposal is None:
                    raise AppError(
                        ErrorCode.NOT_FOUND_OR_UNAVAILABLE,
                        "Proposal not found",
                        details={"proposal_id": snapshot.proposal_id},
                    )
                if proposal.principal_key != principal.key:
                    raise AppError(
                        ErrorCode.FORBIDDEN,
                        "Proposal belongs to another principal",
                    )
                if proposal.digest != snapshot.digest:
                    raise AppError(
                        ErrorCode.STALE_APPROVAL,
                        "Proposal digest does not match the approved snapshot",
                    )
                if _aware(proposal.expires_at) <= now:
                    raise AppError(
                        ErrorCode.STALE_APPROVAL,
                        "Proposal approval has expired",
                    )
                existing = scoped.scalar_one_or_none(
                    scoped.select(OperationRecord).where(
                        OperationRecord.proposal_id == snapshot.proposal_id
                    )
                )
                if existing is not None:
                    raise AppError(
                        ErrorCode.INVALID_INPUT,
                        "An operation already exists for this proposal",
                        details={"operation_id": existing.operation_id},
                    )
                operation = OperationRecord(
                    operation_id=new_id,
                    principal_key=principal.key,
                    proposal_id=snapshot.proposal_id,
                    state=OperationState.CREATING.value,
                    snapshot_json=snapshot_json,
                    snapshot_digest=snapshot.digest,
                    channel_id=snapshot.channel_id,
                    google_sub=snapshot.google_sub,
                    planned_units=planned_units,
                    committed_units=0,
                    resume_count=0,
                    created_at=now,
                    updated_at=now,
                )
                scoped.add(operation)
                scoped.flush()
                for position, video_id in enumerate(snapshot.video_ids):
                    scoped.add(
                        OperationItemRecord(
                            principal_key=principal.key,
                            operation_id=new_id,
                            position=position,
                            video_id=video_id,
                            outcome=ItemOutcome.PENDING.value,
                            attempts=0,
                        )
                    )
                scoped.flush()
                items = self._items(scoped, new_id)
                return _status(operation, items)
        except IntegrityError as exc:
            if "FOREIGN KEY" in str(exc):
                raise
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "An operation already exists for this proposal",
                details={"proposal_id": snapshot.proposal_id},
            ) from exc

    def get_status(self, principal: Principal, operation_id: str) -> OperationStatus:
        """Return the principal's operation or raise ``NOT_FOUND_OR_UNAVAILABLE``."""
        with self._session(principal) as scoped:
            operation = self._require(scoped, operation_id)
            items = self._items(scoped, operation_id)
            return _status(operation, items)

    def find_by_proposal(self, principal: Principal, proposal_id: str) -> OperationStatus | None:
        """Return the operation for *proposal_id* when this principal owns it."""
        with self._session(principal) as scoped:
            operation = scoped.scalar_one_or_none(
                scoped.select(OperationRecord).where(OperationRecord.proposal_id == proposal_id)
            )
            if operation is None:
                return None
            items = self._items(scoped, operation.operation_id)
            return _status(operation, items)

    def load_snapshot(self, principal: Principal, operation_id: str) -> ApprovedSnapshotCopy:
        """Return the persisted snapshot when its digest still matches the row."""
        with self._session(principal) as scoped:
            operation = self._require(scoped, operation_id)
            try:
                snapshot = parse_snapshot(operation.snapshot_json)
            except ValueError as exc:
                raise AppError(
                    ErrorCode.STALE_APPROVAL,
                    "Operation snapshot is unreadable",
                    details={"operation_id": operation_id},
                ) from exc
            if (
                snapshot.digest != operation.snapshot_digest
                or snapshot.proposal_id != operation.proposal_id
                or snapshot.channel_id != operation.channel_id
                or snapshot.principal.key != principal.key
            ):
                raise AppError(
                    ErrorCode.STALE_APPROVAL,
                    "Operation snapshot does not match its digest",
                    details={"operation_id": operation_id},
                )
            return snapshot

    def journal_intent(
        self,
        principal: Principal,
        operation_id: str,
        *,
        position: int,
    ) -> OperationItemStatus:
        """Mark *position* as ``INSERTING`` and count a new attempt when it was pending."""
        now = self._clock.now()
        with self._session(principal) as scoped:
            operation = self._require_open(scoped, operation_id)
            item = self._require_item(scoped, operation_id, position)
            outcome = ItemOutcome(item.outcome)
            if outcome in {ItemOutcome.INSERTED, ItemOutcome.FAILED, ItemOutcome.UNCERTAIN}:
                raise AppError(
                    ErrorCode.INVALID_INPUT,
                    "Operation item cannot accept a new insert intent",
                    details={"position": position, "outcome": outcome.value},
                )
            if outcome is ItemOutcome.PENDING:
                item.attempts += 1
                item.outcome = ItemOutcome.INSERTING.value
            operation.updated_at = now
            scoped.flush()
            return _item_status(item)

    def record_outcome(
        self,
        principal: Principal,
        operation_id: str,
        *,
        position: int,
        outcome: ItemOutcome,
        external_item_id: str | None = None,
        set_external_item_id: bool = False,
        error_code: str | None = None,
        set_error_code: bool = False,
    ) -> OperationItemStatus:
        """Persist the known outcome of a journaled item."""
        if outcome not in {
            ItemOutcome.PENDING,
            ItemOutcome.INSERTED,
            ItemOutcome.FAILED,
            ItemOutcome.UNCERTAIN,
        }:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Item outcome must be a terminal or pending result",
                details={"outcome": outcome.value},
            )
        now = self._clock.now()
        with self._session(principal) as scoped:
            operation = self._require_open(scoped, operation_id)
            item = self._require_item(scoped, operation_id, position)
            item.outcome = outcome.value
            if set_external_item_id:
                item.external_item_id = external_item_id
            if set_error_code:
                item.error_code = error_code
            operation.updated_at = now
            scoped.flush()
            return _item_status(item)

    def update_operation(
        self,
        principal: Principal,
        operation_id: str,
        *,
        state: OperationState | None = None,
        target_playlist_id: str | None = None,
        playlist_id_set: bool = False,
        error_code: str | None = None,
        error_code_set: bool = False,
        committed_units: int | None = None,
        resume_count: int | None = None,
        mark_completed: bool = False,
    ) -> OperationStatus:
        """Update operation-level fields and return the fresh status."""
        if committed_units is not None and committed_units < 0:
            raise AppError(ErrorCode.INVALID_INPUT, "committed_units must be >= 0")
        if resume_count is not None and resume_count < 0:
            raise AppError(ErrorCode.INVALID_INPUT, "resume_count must be >= 0")
        now = self._clock.now()
        with self._session(principal) as scoped:
            operation = self._require(scoped, operation_id)
            if state is not None:
                operation.state = state.value
            if playlist_id_set:
                operation.target_playlist_id = target_playlist_id
            if error_code_set:
                operation.error_code = error_code
            if committed_units is not None:
                operation.committed_units = committed_units
            if resume_count is not None:
                operation.resume_count = resume_count
            if mark_completed and operation.completed_at is None:
                operation.completed_at = now
            operation.updated_at = now
            scoped.flush()
            items = self._items(scoped, operation_id)
            return _status(operation, items)

    def purge_terminal(self, principal: Principal, *, older_than: datetime) -> int:
        """Delete this principal's completed or failed operations at or before *older_than*."""
        cutoff = _aware(older_than)
        with self._session(principal) as scoped:
            operations = scoped.scalars(
                scoped.select(OperationRecord).where(
                    OperationRecord.state.in_(tuple(_TERMINAL_STATES)),
                    OperationRecord.completed_at.is_not(None),
                    OperationRecord.completed_at <= cutoff,
                )
            )
            removed = 0
            for operation in operations:
                items = self._items(scoped, operation.operation_id)
                for item in items:
                    scoped.delete(item)
                scoped.delete(operation)
                removed += 1
            scoped.flush()
            return removed

    def _validate_snapshot(self, principal: Principal, snapshot: ApprovedSnapshotSpec) -> None:
        if snapshot.principal.key != principal.key:
            raise AppError(ErrorCode.FORBIDDEN, "Snapshot principal does not match caller")
        if not snapshot.proposal_id.strip() or not snapshot.digest.strip():
            raise AppError(ErrorCode.INVALID_INPUT, "Approved snapshot is incomplete")
        if not snapshot.channel_id.strip() or not snapshot.title.strip():
            raise AppError(ErrorCode.INVALID_INPUT, "Approved snapshot is incomplete")
        if not snapshot.google_sub.strip():
            raise AppError(ErrorCode.INVALID_INPUT, "Approved snapshot is incomplete")
        if len(set(snapshot.video_ids)) != len(snapshot.video_ids):
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Approved snapshot contains duplicate videos",
            )

    def _require(self, scoped: ScopedSession, operation_id: str) -> OperationRecord:
        operation = scoped.scalar_one_or_none(
            scoped.select(OperationRecord).where(OperationRecord.operation_id == operation_id)
        )
        if operation is None:
            raise AppError(
                ErrorCode.NOT_FOUND_OR_UNAVAILABLE,
                "Operation not found",
                details={"operation_id": operation_id},
            )
        return operation

    def _require_open(self, scoped: ScopedSession, operation_id: str) -> OperationRecord:
        operation = self._require(scoped, operation_id)
        if operation.state in _TERMINAL_STATES:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Terminal operation cannot be journaled",
                details={"operation_id": operation_id, "state": operation.state},
            )
        return operation

    def _require_item(
        self,
        scoped: ScopedSession,
        operation_id: str,
        position: int,
    ) -> OperationItemRecord:
        item = scoped.scalar_one_or_none(
            scoped.select(OperationItemRecord).where(
                OperationItemRecord.operation_id == operation_id,
                OperationItemRecord.position == position,
            )
        )
        if item is None:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Operation item not found",
                details={"operation_id": operation_id, "position": position},
            )
        return item

    def _items(self, scoped: ScopedSession, operation_id: str) -> Sequence[OperationItemRecord]:
        return scoped.scalars(
            scoped.select(OperationItemRecord)
            .where(OperationItemRecord.operation_id == operation_id)
            .order_by(OperationItemRecord.position)
        )


def _item_status(item: OperationItemRecord) -> OperationItemStatus:
    return OperationItemStatus(
        position=item.position,
        video_id=item.video_id,
        outcome=ItemOutcome(item.outcome),
        external_item_id=item.external_item_id,
        error_code=item.error_code,
        attempts=item.attempts,
    )


def _status(operation: OperationRecord, items: Sequence[OperationItemRecord]) -> OperationStatus:
    ordered = sorted(items, key=lambda item: item.position)
    return OperationStatus(
        operation_id=operation.operation_id,
        proposal_id=operation.proposal_id,
        state=OperationState(operation.state),
        target_playlist_id=operation.target_playlist_id,
        channel_id=operation.channel_id,
        planned_units=operation.planned_units,
        committed_units=operation.committed_units,
        resume_count=operation.resume_count,
        error_code=operation.error_code,
        items=tuple(_item_status(item) for item in ordered),
        created_at=operation.created_at,
        updated_at=operation.updated_at,
        completed_at=operation.completed_at,
    )
