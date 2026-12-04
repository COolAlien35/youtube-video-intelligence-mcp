"""Startup recovery scan for interrupted playlist writes and stale proposals."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import update

from yt_intel.common import SystemClock
from yt_intel.operations.models import ItemOutcome, OperationState
from yt_intel.proposals.repo import ProposalRepo
from yt_intel.storage import session_scope
from yt_intel.storage.models import OperationItemRecord, OperationRecord

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from yt_intel.common.clock import Clock

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecoveryReport:
    """Summary of interrupted work reclassified during startup recovery."""

    uncertain_items: int
    uncertain_operations: int
    expired_proposals: int


class RecoveryScan:
    """Marks interrupted in-flight writes uncertain at startup without calling YouTube."""

    def __init__(
        self,
        engine: Engine,
        *,
        clock: Clock | None = None,
        approval_ttl_seconds: int = 300,
    ) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()
        self._approval_ttl_seconds = approval_ttl_seconds

    def run(self) -> RecoveryReport:
        """Reclassify interrupted writes and expire due proposals."""
        now = self._clock.now()
        with session_scope(self._engine) as session:
            item_res = session.execute(
                update(OperationItemRecord)
                .where(OperationItemRecord.outcome == ItemOutcome.INSERTING.value)
                .values(outcome=ItemOutcome.UNCERTAIN.value)
            )
            op_res = session.execute(
                update(OperationRecord)
                .where(OperationRecord.state == OperationState.CREATING.value)
                .values(
                    state=OperationState.OUTCOME_UNCERTAIN.value,
                    updated_at=now,
                )
            )
            uncertain_items = int(getattr(item_res, "rowcount", 0) or 0)
            uncertain_ops = int(getattr(op_res, "rowcount", 0) or 0)

        expired_proposals = ProposalRepo(
            self._engine,
            clock=self._clock,
            approval_ttl_seconds=self._approval_ttl_seconds,
        ).expire_due(now)

        report = RecoveryReport(
            uncertain_items=uncertain_items,
            uncertain_operations=uncertain_ops,
            expired_proposals=expired_proposals,
        )
        _LOG.info(
            "Startup recovery scan completed",
            extra={
                "uncertain_items": uncertain_items,
                "uncertain_operations": uncertain_ops,
                "expired_proposals": expired_proposals,
            },
        )
        return report
