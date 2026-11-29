"""Unit tests for ProposalRepo.expire_due()."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import FakeClock, Principal
from yt_intel.common.errors import ApprovalInvalidError, ProposalExpiredError
from yt_intel.config import Settings
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot, ProposalState
from yt_intel.storage import get_engine, init_db

if TYPE_CHECKING:
    from pathlib import Path

_T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
_ALICE = Principal(issuer="https://issuer.example", subject="alice")
_BOB = Principal(issuer="https://issuer.example", subject="bob")


def _snap(title: str = "Mix") -> ProposalSnapshot:
    return ProposalSnapshot(
        title=title,
        description="desc",
        privacy="private",
        video_ids=("SYNV_000001",),
        constraints=PlaylistConstraints(topic="optics", max_total_seconds=3600),
        channel_id="UC_chan",
        google_sub="alice",
    )


def test_expire_due_expires_only_due_proposals_and_kills_handles(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "data"))
    init_db(engine)
    clock = FakeClock(_T0)
    repo = ProposalRepo(engine, clock=clock, approval_ttl_seconds=300)

    due = repo.create_draft(_ALICE, _snap("Due"))
    handle = repo.issue_approval(_ALICE, due.proposal_id, request_id="r1")

    clock.advance(200)
    fresh = repo.create_draft(_BOB, _snap("Fresh"))

    # At +299s from _T0, `due` is not yet expired
    assert repo.expire_due(_T0 + timedelta(seconds=299)) == 0
    assert repo.get(_ALICE, due.proposal_id).state is ProposalState.PROPOSED

    # At +300s from _T0, `due` expires while `fresh` stays PROPOSED
    assert repo.expire_due(_T0 + timedelta(seconds=300)) == 1
    assert repo.expire_due(_T0 + timedelta(seconds=300)) == 0  # idempotent
    assert repo.get(_ALICE, due.proposal_id).state is ProposalState.EXPIRED
    assert repo.get(_BOB, fresh.proposal_id).state is ProposalState.PROPOSED

    with pytest.raises((ApprovalInvalidError, ProposalExpiredError)):
        repo.consume_approval(_ALICE, due.proposal_id, handle.handle, request_id="r2")

    engine.dispose()
