"""Automated retention cleanup runner enforcing SRS DATA-22 through DATA-26."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import and_, delete, func, select, text, update

from yt_intel.common import SystemClock
from yt_intel.operations.models import OperationState
from yt_intel.proposals.repo import ProposalRepo
from yt_intel.proposals.states import TERMINAL_STATES
from yt_intel.storage import session_scope
from yt_intel.storage.models import (
    ApprovalRecord,
    CacheEntryRecord,
    DeletionRequestRecord,
    GoogleGrantRecord,
    OperationRecord,
    ProposalRecord,
    RetentionRunRecord,
)

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from yt_intel.common.clock import Clock
    from yt_intel.config import Settings

_LOG = logging.getLogger(__name__)

_FIVE_MINUTES = timedelta(minutes=5)
_TWENTY_FOUR_HOURS = timedelta(hours=24)
_SEVEN_DAYS = timedelta(days=7)
_THIRTY_DAYS = timedelta(days=30)
_TERMINAL_PROPOSAL_VALUES = tuple(s.value for s in TERMINAL_STATES)
_TERMINAL_OP_VALUES = (
    OperationState.COMPLETED.value,
    OperationState.FAILED.value,
)
_NON_TERMINAL_OP_VALUES = (
    OperationState.CREATING.value,
    OperationState.PARTIALLY_COMPLETED.value,
    OperationState.OUTCOME_UNCERTAIN.value,
    OperationState.RECONCILIATION.value,
)


@dataclass(frozen=True)
class RetentionReport:
    """Non-sensitive counts from a single retention cleanup pass."""

    run_id: str
    skipped_locked: bool = False
    expired_proposals: int = 0
    purged_approvals: int = 0
    failed_stale_operations: int = 0
    purged_terminal_operations: int = 0
    purged_terminal_proposals: int = 0
    purged_revoked_grants: int = 0
    completed_deletions: int = 0
    overdue_deletions: int = 0
    purged_cache_entries: int = 0
    errors: tuple[str, ...] = field(default_factory=tuple)


class RetentionRunner:
    """Enforces 5m / 24h / 7d / 30d retention windows with a DB lock row."""

    def __init__(
        self,
        engine: Engine,
        settings: Settings | None = None,
        *,
        clock: Clock | None = None,
    ) -> None:
        self._engine = engine
        self._settings = settings
        self._clock = clock or SystemClock()

    def _acquire_lock(self, run_id: str, now: datetime) -> bool:
        stale_cutoff = now - _FIVE_MINUTES
        with session_scope(self._engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            # Reclaim any stale lock row left by an aborted process.
            session.execute(
                update(RetentionRunRecord)
                .where(
                    and_(
                        RetentionRunRecord.status == "running",
                        RetentionRunRecord.started_at <= stale_cutoff,
                    )
                )
                .values(status="failed", completed_at=now)
            )
            active = session.scalar(
                select(func.count())
                .select_from(RetentionRunRecord)
                .where(RetentionRunRecord.status == "running")
            )
            if active and active > 0:
                return False
            session.add(
                RetentionRunRecord(
                    run_id=run_id,
                    status="running",
                    started_at=now,
                )
            )
        return True

    def _release_lock(self, run_id: str, now: datetime, *, failed: bool = False) -> None:
        with session_scope(self._engine) as session:
            session.execute(
                update(RetentionRunRecord)
                .where(RetentionRunRecord.run_id == run_id)
                .values(
                    status="failed" if failed else "completed",
                    completed_at=now,
                )
            )

    def run_once(self, now: datetime | None = None) -> RetentionReport:
        """Execute all retention jobs once and return a non-sensitive report."""
        ts = now if now is not None else self._clock.now()
        run_id = f"ret_{uuid.uuid4().hex[:12]}"
        if not self._acquire_lock(run_id, ts):
            _LOG.info("Retention run skipped: another run is active")
            return RetentionReport(run_id=run_id, skipped_locked=True)

        errors: list[str] = []
        expired_proposals = 0
        purged_approvals = 0
        failed_stale_operations = 0
        purged_terminal_operations = 0
        purged_terminal_proposals = 0
        purged_revoked_grants = 0
        completed_deletions = 0
        overdue_deletions = 0
        purged_cache_entries = 0

        try:
            # 1. 5-minute window: expire due proposals & purge expired/revoked approval handles
            try:
                ttl = self._settings.approval_ttl_seconds if self._settings else 300
                repo = ProposalRepo(self._engine, clock=self._clock, approval_ttl_seconds=ttl)
                expired_proposals = repo.expire_due(ts)
                cutoff_5m = ts - _FIVE_MINUTES
                with session_scope(self._engine) as session:
                    res = session.execute(
                        delete(ApprovalRecord).where(ApprovalRecord.expires_at <= cutoff_5m)
                    )
                    purged_approvals = int(getattr(res, "rowcount", 0) or 0)
            except Exception as exc:
                errors.append(f"5m_window:{type(exc).__name__}")

            # 2. 24-hour window: fail stale non-terminal operations, purge terminal ops & proposals
            try:
                cutoff_24h = ts - _TWENTY_FOUR_HOURS
                with session_scope(self._engine) as session:
                    stale_res = session.execute(
                        update(OperationRecord)
                        .where(
                            and_(
                                OperationRecord.state.in_(_NON_TERMINAL_OP_VALUES),
                                OperationRecord.updated_at <= cutoff_24h,
                            )
                        )
                        .values(
                            state=OperationState.FAILED.value,
                            error_code="WORKFLOW_EXPIRED",
                            completed_at=ts,
                            updated_at=ts,
                        )
                    )
                    failed_stale_operations = int(getattr(stale_res, "rowcount", 0) or 0)

                    op_del = session.execute(
                        delete(OperationRecord).where(
                            and_(
                                OperationRecord.state.in_(_TERMINAL_OP_VALUES),
                                OperationRecord.updated_at <= cutoff_24h,
                            )
                        )
                    )
                    purged_terminal_operations = int(getattr(op_del, "rowcount", 0) or 0)

                    referenced_proposals = select(OperationRecord.proposal_id)
                    prop_del = session.execute(
                        delete(ProposalRecord).where(
                            and_(
                                ProposalRecord.state.in_(_TERMINAL_PROPOSAL_VALUES),
                                ProposalRecord.created_at <= cutoff_24h,
                                ProposalRecord.proposal_id.not_in(referenced_proposals),
                            )
                        )
                    )
                    purged_terminal_proposals = int(getattr(prop_del, "rowcount", 0) or 0)
            except Exception as exc:
                errors.append(f"24h_window:{type(exc).__name__}")

            # 3. 7-day window: deletion requests & revoked grants backstop
            try:
                cutoff_7d = ts - _SEVEN_DAYS
                with session_scope(self._engine) as session:
                    grant_del = session.execute(
                        delete(GoogleGrantRecord).where(
                            and_(
                                GoogleGrantRecord.status != "active",
                                GoogleGrantRecord.updated_at <= cutoff_7d,
                            )
                        )
                    )
                    purged_revoked_grants = int(getattr(grant_del, "rowcount", 0) or 0)

                    pending_reqs = list(
                        session.scalars(
                            select(DeletionRequestRecord).where(
                                DeletionRequestRecord.progress == "pending"
                            )
                        )
                    )
                    for req in pending_reqs:
                        pkey = req.principal_key
                        session.execute(
                            delete(OperationRecord).where(OperationRecord.principal_key == pkey)
                        )
                        session.execute(
                            delete(ProposalRecord).where(ProposalRecord.principal_key == pkey)
                        )
                        session.execute(
                            delete(CacheEntryRecord).where(CacheEntryRecord.principal_key == pkey)
                        )
                        session.execute(
                            delete(GoogleGrantRecord).where(GoogleGrantRecord.principal_key == pkey)
                        )
                        req.progress = "completed"
                        req.completed_at = ts
                        completed_deletions += 1

                    overdue_count = session.scalar(
                        select(func.count())
                        .select_from(DeletionRequestRecord)
                        .where(
                            and_(
                                DeletionRequestRecord.progress != "completed",
                                DeletionRequestRecord.deadline <= ts,
                            )
                        )
                    )
                    overdue_deletions = int(overdue_count or 0)
            except Exception as exc:
                errors.append(f"7d_window:{type(exc).__name__}")

            # 4. 30-day window: purge cached YouTube API data at 30-day ceiling from fetched_at
            try:
                cutoff_30d = ts - _THIRTY_DAYS
                with session_scope(self._engine) as session:
                    cache_del = session.execute(
                        delete(CacheEntryRecord).where(CacheEntryRecord.fetched_at <= cutoff_30d)
                    )
                    purged_cache_entries = int(getattr(cache_del, "rowcount", 0) or 0)
            except Exception as exc:
                errors.append(f"30d_window:{type(exc).__name__}")
        finally:
            self._release_lock(run_id, self._clock.now(), failed=bool(errors))

        report = RetentionReport(
            run_id=run_id,
            expired_proposals=expired_proposals,
            purged_approvals=purged_approvals,
            failed_stale_operations=failed_stale_operations,
            purged_terminal_operations=purged_terminal_operations,
            purged_terminal_proposals=purged_terminal_proposals,
            purged_revoked_grants=purged_revoked_grants,
            completed_deletions=completed_deletions,
            overdue_deletions=overdue_deletions,
            purged_cache_entries=purged_cache_entries,
            errors=tuple(errors),
        )
        _LOG.info(
            "Retention pass finished",
            extra={
                "run_id": run_id,
                "expired_proposals": expired_proposals,
                "purged_cache_entries": purged_cache_entries,
                "overdue_deletions": overdue_deletions,
                "error_count": len(errors),
            },
        )
        return report

    def last_completed_at(self) -> datetime | None:
        """Return the timestamp of the most recent completed retention pass, if any."""
        with session_scope(self._engine) as session:
            return session.scalar(
                select(func.max(RetentionRunRecord.completed_at)).where(
                    RetentionRunRecord.status == "completed"
                )
            )
