"""SRS proposal state machine and allowed transitions."""

from __future__ import annotations

from enum import StrEnum


class ProposalState(StrEnum):
    """Lifecycle states for an FR-5 playlist proposal."""

    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    CREATING = "CREATING"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    OUTCOME_UNCERTAIN = "OUTCOME_UNCERTAIN"
    RECONCILIATION = "RECONCILIATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"


TERMINAL_STATES: frozenset[ProposalState] = frozenset(
    {
        ProposalState.COMPLETED,
        ProposalState.FAILED,
        ProposalState.EXPIRED,
        ProposalState.REJECTED,
        ProposalState.SUPERSEDED,
    }
)

ALLOWED_TRANSITIONS: dict[ProposalState, frozenset[ProposalState]] = {
    ProposalState.PROPOSED: frozenset(
        {
            ProposalState.APPROVED,
            ProposalState.REJECTED,
            ProposalState.SUPERSEDED,
            ProposalState.EXPIRED,
        }
    ),
    ProposalState.APPROVED: frozenset(
        {
            ProposalState.CREATING,
            ProposalState.EXPIRED,
            ProposalState.SUPERSEDED,
        }
    ),
    ProposalState.CREATING: frozenset(
        {
            ProposalState.COMPLETED,
            ProposalState.PARTIALLY_COMPLETED,
            ProposalState.FAILED,
            ProposalState.OUTCOME_UNCERTAIN,
        }
    ),
    ProposalState.PARTIALLY_COMPLETED: frozenset({ProposalState.RECONCILIATION}),
    ProposalState.OUTCOME_UNCERTAIN: frozenset({ProposalState.RECONCILIATION}),
    ProposalState.RECONCILIATION: frozenset(
        {
            ProposalState.CREATING,
            ProposalState.COMPLETED,
            ProposalState.PARTIALLY_COMPLETED,
            ProposalState.FAILED,
        }
    ),
    ProposalState.COMPLETED: frozenset(),
    ProposalState.FAILED: frozenset(),
    ProposalState.REJECTED: frozenset(),
    ProposalState.SUPERSEDED: frozenset(),
    ProposalState.EXPIRED: frozenset(),
}
