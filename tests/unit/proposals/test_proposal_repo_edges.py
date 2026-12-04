"""Edge-case unit tests for ProposalRepo transitions and approval issuance guards."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import update

from yt_intel.common import FakeClock, Principal
from yt_intel.common.errors import (
    ApprovalInvalidError,
    InvalidTransitionError,
    ProposalExpiredError,
)
from yt_intel.config import Settings
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot, ProposalState
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import ProposalRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def _snapshot() -> ProposalSnapshot:
    return ProposalSnapshot(
        title="Optics Mix",
        description="Curated optics",
        privacy="private",
        video_ids=("SYNV_000001", "SYNV_000002"),
        constraints=PlaylistConstraints(topic="optics", max_total_seconds=3600),
        channel_id="UC_alice_channel",
        google_sub="alice",
    )


def test_proposal_repo_transition_and_approval_guards(tmp_path: Path) -> None:
    t0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    clock = FakeClock(t0)
    principal = Principal("https://issuer.example", "alice")
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "data"))
    init_db(engine)
    repo = ProposalRepo(engine, clock=clock, approval_ttl_seconds=300)

    created = repo.create_draft(principal, _snapshot())
    assert created.state is ProposalState.PROPOSED

    # Invalid state machine edge
    with pytest.raises(InvalidTransitionError):
        repo.transition(
            principal,
            created.proposal_id,
            expected=ProposalState.PROPOSED,
            to=ProposalState.COMPLETED,
        )

    # Wrong expected against current PROPOSED state
    with pytest.raises(InvalidTransitionError):
        repo.transition(
            principal,
            created.proposal_id,
            expected=ProposalState.APPROVED,
            to=ProposalState.CREATING,
        )

    # Digest mismatch prevents issuing an approval
    tampered = repo.create_draft(principal, _snapshot())
    with session_scope(engine) as session:
        session.execute(
            update(ProposalRecord)
            .where(ProposalRecord.proposal_id == tampered.proposal_id)
            .values(digest="0" * 64)
        )
    with pytest.raises(ApprovalInvalidError):
        repo.issue_approval(principal, tampered.proposal_id)

    # Rejecting proposal makes issue_approval raise InvalidTransitionError
    repo.transition(
        principal,
        created.proposal_id,
        expected=ProposalState.PROPOSED,
        to=ProposalState.REJECTED,
    )
    with pytest.raises(InvalidTransitionError):
        repo.issue_approval(principal, created.proposal_id)

    # Expiry prevents transition to REJECTED or issuing a fresh approval
    expiring = repo.create_draft(principal, _snapshot())
    clock.advance(301)
    with pytest.raises(ProposalExpiredError):
        repo.transition(
            principal,
            expiring.proposal_id,
            expected=ProposalState.PROPOSED,
            to=ProposalState.REJECTED,
        )
    with pytest.raises(ProposalExpiredError):
        repo.issue_approval(principal, expiring.proposal_id)
    engine.dispose()
