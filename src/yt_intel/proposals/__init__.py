"""Proposal state machine, immutable snapshots, and single-use approval repository."""

from .repo import ApprovalHandle, Proposal, ProposalRepo
from .snapshot import ApprovedSnapshot, ProposalSnapshot, digest
from .states import ALLOWED_TRANSITIONS, TERMINAL_STATES, ProposalState

__all__ = [
    "ALLOWED_TRANSITIONS",
    "TERMINAL_STATES",
    "ApprovalHandle",
    "ApprovedSnapshot",
    "Proposal",
    "ProposalRepo",
    "ProposalSnapshot",
    "ProposalState",
    "digest",
]
