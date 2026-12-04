"""Unit tests for ProposalRepo approval mismatch, edit state guards, and purge_terminal."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import update

from yt_intel.common import Principal
from yt_intel.common.errors import (
    ApprovalInvalidError,
    InvalidTransitionError,
    ProposalExpiredError,
    ProposalNotFoundError,
)
from yt_intel.config import Settings
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot, ProposalState
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import ApprovalRecord, ProposalRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


class _MutableClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now = self._now + delta


def _snapshot() -> ProposalSnapshot:
    return ProposalSnapshot(
        title="Study",
        description="Playlist",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        constraints=PlaylistConstraints(max_total_seconds=600),
        channel_id="UC_ALICE",
        google_sub="gsub-alice",
    )


def test_consume_approval_rejects_empty_and_mismatched_bindings(tmp_path: Path) -> None:
    clock = _MutableClock(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "prop1"))
    init_db(engine)
    repo = ProposalRepo(engine, clock=clock)
    alice = Principal("https://issuer.example", "alice")

    prop = repo.create_draft(alice, _snapshot())
    issued = repo.issue_approval(alice, prop.proposal_id, request_id="req-1")

    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(alice, prop.proposal_id, "", request_id="req-2")

    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(
            alice, prop.proposal_id, issued.handle, request_id="req-2", current_google_sub="wrong"
        )

    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(
            alice, prop.proposal_id, issued.handle, request_id="req-2", current_channel_id="UC_X"
        )

    # Mismatched approval handle channel_id / account_ref -> ApprovalInvalidError
    with session_scope(engine) as session:
        session.execute(
            update(ApprovalRecord)
            .where(ApprovalRecord.proposal_id == prop.proposal_id)
            .values(channel_id="UC_STALE")
        )
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(alice, prop.proposal_id, issued.handle, request_id="req-2")

    # Mismatched approval digest -> ApprovalInvalidError
    with session_scope(engine) as session:
        session.execute(
            update(ApprovalRecord)
            .where(ApprovalRecord.proposal_id == prop.proposal_id)
            .values(channel_id="UC_ALICE", digest="0" * 64)
        )
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(alice, prop.proposal_id, issued.handle, request_id="req-2")

    # Approval handle expired before proposal expired -> ProposalExpiredError
    with session_scope(engine) as session:
        session.execute(
            update(ApprovalRecord)
            .where(ApprovalRecord.proposal_id == prop.proposal_id)
            .values(digest=prop.digest, expires_at=clock.now() - timedelta(seconds=1))
        )
    with pytest.raises(ProposalExpiredError):
        repo.consume_approval(alice, prop.proposal_id, issued.handle, request_id="req-2")

    # Proposal digest tampered -> ApprovalInvalidError
    with session_scope(engine) as session:
        session.execute(
            update(ProposalRecord)
            .where(ProposalRecord.proposal_id == prop.proposal_id)
            .values(digest="0" * 64)
        )
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(alice, prop.proposal_id, issued.handle, request_id="req-2")


def test_edit_state_guards_and_purge_terminal(tmp_path: Path) -> None:
    clock = _MutableClock(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "prop2"))
    init_db(engine)
    repo = ProposalRepo(engine, approval_ttl_seconds=300, clock=clock)
    alice = Principal("https://issuer.example", "alice")

    rejected = repo.create_draft(alice, _snapshot())
    repo.transition(
        alice,
        rejected.proposal_id,
        expected=ProposalState.PROPOSED,
        to=ProposalState.REJECTED,
    )
    with pytest.raises(InvalidTransitionError):
        repo.edit(alice, rejected.proposal_id, {"title": "New"})

    expirable = repo.create_draft(alice, _snapshot())
    clock.advance(timedelta(seconds=301))
    with pytest.raises(ProposalExpiredError):
        repo.edit(alice, expirable.proposal_id, {"title": "New"})
    assert repo.expire_due() == 1

    # Keep another terminal proposal within window, purge older terminal ones
    clock.advance(timedelta(hours=25))
    fresh_rejected = repo.create_draft(alice, _snapshot())
    repo.transition(
        alice,
        fresh_rejected.proposal_id,
        expected=ProposalState.PROPOSED,
        to=ProposalState.REJECTED,
    )

    removed = repo.purge_terminal(older_than=timedelta(hours=24))
    assert removed == 2
    with pytest.raises(ProposalNotFoundError):
        repo.get(alice, rejected.proposal_id)
    with pytest.raises(ProposalNotFoundError):
        repo.get(alice, expirable.proposal_id)
    assert repo.get(alice, fresh_rejected.proposal_id).state is ProposalState.REJECTED
