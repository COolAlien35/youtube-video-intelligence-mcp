"""Unit and integration tests for Phase 6 Person B proposal state machine and MRTR flow."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from yt_intel.common import FakeClock, Principal
from yt_intel.common.errors import (
    ApprovalInvalidError,
    InvalidTransitionError,
    ProposalExpiredError,
    ProposalNotFoundError,
    WriteScopeRequiredError,
)
from yt_intel.config import Settings
from yt_intel.operations import OperationRepo, PlaylistExecutor
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATES,
    ProposalRepo,
    ProposalSnapshot,
    ProposalState,
    digest,
)
from yt_intel.provider.fixture import FixtureProvider
from yt_intel.provider.write import YOUTUBE_WRITE_SCOPE, ChannelRequiredError, Fault
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import PrincipalLimiter, QuotaPlanner, QuotaService
from yt_intel.services.playlist_proposal import (
    PlaylistConfirmService,
    PlaylistProposalService,
    ProposalRequest,
)
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import ApprovalRecord

_T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
_ALICE = Principal(issuer="https://issuer.example", subject="alice")
_BOB = Principal(issuer="https://issuer.example", subject="bob")


def _snapshot(
    *, title: str = "Optics Mix", video_ids: tuple[str, ...] = ("SYNV_000001", "SYNV_000002")
) -> ProposalSnapshot:
    return ProposalSnapshot(
        title=title,
        description="Curated optics",
        privacy="private",
        video_ids=video_ids,
        constraints=PlaylistConstraints(topic="optics", max_total_seconds=3600),
        channel_id="UC_alice_channel",
        google_sub="alice",
    )


class _StubTokens:
    def __init__(self, scopes: tuple[str, ...] = (YOUTUBE_WRITE_SCOPE,)) -> None:
        self._scopes = scopes

    def access_token(self, principal: Principal, *, required_scopes: tuple[str, ...] = ()) -> str:
        del principal
        if any(s not in self._scopes for s in required_scopes):
            from yt_intel.common.errors import ReauthorizationRequiredError

            raise ReauthorizationRequiredError()
        return "tok"


def test_state_machine_exhaustively() -> None:
    for state in ProposalState:
        allowed = ALLOWED_TRANSITIONS[state]
        if state in TERMINAL_STATES:
            assert allowed == frozenset()


def test_snapshot_digest_is_deterministic_order_sensitive_and_nfc() -> None:
    s1 = _snapshot(title="Cafe\u0301 Mix", video_ids=("SYNV_000001", "SYNV_000002"))
    s2 = _snapshot(title="Caf\u00e9 Mix", video_ids=("SYNV_000001", "SYNV_000002"))
    s_reordered = _snapshot(title="Caf\u00e9 Mix", video_ids=("SYNV_000002", "SYNV_000001"))

    assert digest(_ALICE.key, s1) == digest(_ALICE.key, s2)
    assert digest(_ALICE.key, s1) != digest(_ALICE.key, s_reordered)
    assert digest(_ALICE.key, s1) != digest(_BOB.key, s1)


def test_proposal_repo_transitions_expiry_handle_hashing_and_edit_invalidation(
    tmp_path: Path,
) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    engine = get_engine(settings)
    init_db(engine)
    clock = FakeClock(_T0)
    repo = ProposalRepo(engine, clock=clock, approval_ttl_seconds=300)

    draft = repo.create_draft(_ALICE, _snapshot())
    assert draft.state is ProposalState.PROPOSED

    # Principal isolation
    with pytest.raises(ProposalNotFoundError):
        repo.get(_BOB, draft.proposal_id)

    # Invalid transition raises
    with pytest.raises(InvalidTransitionError):
        repo.transition(
            _ALICE, draft.proposal_id, expected=ProposalState.PROPOSED, to=ProposalState.COMPLETED
        )

    # Handle is hashed in DB and never stored raw
    handle = repo.issue_approval(_ALICE, draft.proposal_id, request_id="req-1")
    with session_scope(engine) as db:
        row = db.scalar(
            select(ApprovalRecord).where(ApprovalRecord.proposal_id == draft.proposal_id)
        )
        assert row is not None
        assert row.handle_hash != handle.handle

    # Same-request issue + consume rejected
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(_ALICE, draft.proposal_id, handle.handle, request_id="req-1")

    # Wrong principal rejected
    with pytest.raises(ProposalNotFoundError):
        repo.consume_approval(_BOB, draft.proposal_id, handle.handle, request_id="req-2")

    # Rejected edit (unowned channel) still invalidates outstanding handle
    with pytest.raises(ApprovalInvalidError):
        repo.edit(
            _ALICE,
            draft.proposal_id,
            {"channel_id": "UC_someone_else"},
            owned_channel_id="UC_alice_channel",
        )
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(_ALICE, draft.proposal_id, handle.handle, request_id="req-2")

    # Valid edit supersedes old proposal and creates a new draft
    handle2 = repo.issue_approval(_ALICE, draft.proposal_id, request_id="req-3")
    edited = repo.edit(_ALICE, draft.proposal_id, {"title": "New Optics Title"})
    assert edited.proposal_id != draft.proposal_id
    assert repo.get(_ALICE, draft.proposal_id).state is ProposalState.SUPERSEDED
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(_ALICE, draft.proposal_id, handle2.handle, request_id="req-4")

    # Single-use consume works on new draft, replay fails
    handle3 = repo.issue_approval(_ALICE, edited.proposal_id, request_id="req-5")
    approved = repo.consume_approval(
        _ALICE,
        edited.proposal_id,
        handle3.handle,
        request_id="req-6",
        current_google_sub="alice",
        current_channel_id="UC_alice_channel",
    )
    assert approved.title == "New Optics Title"
    with pytest.raises(ApprovalInvalidError):
        repo.consume_approval(_ALICE, edited.proposal_id, handle3.handle, request_id="req-7")

    # Expiry via injected clock
    draft2 = repo.create_draft(_ALICE, _snapshot())
    clock.advance(301)
    with pytest.raises(ProposalExpiredError):
        repo.issue_approval(_ALICE, draft2.proposal_id, request_id="req-8")
    assert repo.get(_ALICE, draft2.proposal_id).state is ProposalState.EXPIRED

    engine.dispose()


async def test_propose_and_confirm_end_to_end_and_missing_scope_or_channel(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        playlist_writes_enabled=True,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=True,
    )
    engine = get_engine(settings)
    init_db(engine)
    fixtures_root = Path(__file__).resolve().parents[2] / "fixtures" / "youtube"
    read_provider = FixtureProvider(fixtures_root)
    write_provider = FixtureWritePlaylistProvider()
    planner = QuotaPlanner(QuotaService(engine, settings))
    limiter = PrincipalLimiter(engine, settings)
    repo = ProposalRepo(engine)
    op_repo = OperationRepo(engine)
    executor = PlaylistExecutor(
        engine=engine,
        settings=settings,
        provider=write_provider,
        token_source=_StubTokens(),
        planner=planner,
        limiter=limiter,
        repo=op_repo,
        proposals=repo,
    )

    # Missing write scope fails early with zero writes
    no_scope_svc = PlaylistProposalService(
        settings=settings,
        read_provider=read_provider,
        write_provider=write_provider,
        token_source=_StubTokens(scopes=()),  # type: ignore[arg-type]
        planner=planner,
        limiter=limiter,
        repo=repo,
    )
    with pytest.raises(WriteScopeRequiredError):
        await no_scope_svc.propose(
            _ALICE, ProposalRequest(topic="discovery", max_total_seconds=7200)
        )
    assert sum(write_provider.calls.values()) == 0

    # Missing channel fails with ChannelRequiredError and zero writes
    no_chan_write = FixtureWritePlaylistProvider(
        faults=[Fault(op="get_my_channel", at=0, kind="signup_required")]
    )
    no_chan_svc = PlaylistProposalService(
        settings=settings,
        read_provider=read_provider,
        write_provider=no_chan_write,
        token_source=_StubTokens(),  # type: ignore[arg-type]
        planner=planner,
        limiter=limiter,
        repo=repo,
    )
    with pytest.raises(ChannelRequiredError):
        await no_chan_svc.propose(
            _ALICE, ProposalRequest(topic="discovery", max_total_seconds=7200)
        )
    assert no_chan_write.calls.get("create_playlist", 0) == 0

    # Happy path: propose -> round_one (zero writes) -> round_two approve -> COMPLETED
    propose_svc = PlaylistProposalService(
        settings=settings,
        read_provider=read_provider,
        write_provider=write_provider,
        token_source=_StubTokens(),  # type: ignore[arg-type]
        planner=planner,
        limiter=limiter,
        repo=repo,
    )
    confirm_svc = PlaylistConfirmService(
        repo=repo, executor=executor, write_provider=write_provider
    )

    preview = await propose_svc.propose(
        _ALICE, ProposalRequest(topic="discovery", max_total_seconds=7200, max_items=5)
    )
    assert preview.writes_made is False
    assert preview.visibility == "private"
    assert preview.item_count > 0
    assert write_provider.calls.get("create_playlist", 0) == 0

    r1 = confirm_svc.round_one(_ALICE, preview.proposal_id, request_id="r1")
    assert r1.writes_made is False
    assert write_provider.calls.get("create_playlist", 0) == 0

    r2 = await confirm_svc.round_two(
        _ALICE,
        preview.proposal_id,
        decision="approve",
        handle=r1.approval_handle,
        request_id="r2",
    )
    assert r2.state == "COMPLETED"
    assert write_provider.calls["create_playlist"] == 1
    assert write_provider.calls["insert_playlist_item"] == preview.item_count

    engine.dispose()
