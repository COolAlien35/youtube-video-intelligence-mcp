"""Unit tests for reconciliation and remaining-only resume."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text

from yt_intel.common import AppError, ErrorCode, FakeClock, Principal
from yt_intel.config import Settings
from yt_intel.operations.executor import PlaylistExecutor
from yt_intel.operations.models import (
    ApprovedSnapshotCopy,
    ItemOutcome,
    OperationState,
    OutcomeUncertainError,
    ReconciliationAmbiguousError,
    ReconciliationOutcome,
)
from yt_intel.operations.reconciler import Reconciler
from yt_intel.operations.repo import OperationRepo
from yt_intel.provider.write import Fault
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import QuotaPlanner, QuotaService
from yt_intel.quota.limits import PrincipalLimiter
from yt_intel.storage import ProposalRecord, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from yt_intel.provider.write import (
        ChannelInfo,
        CreatedItem,
        CreatedPlaylist,
        PlaylistSummaryInfo,
        RemotePlaylistItem,
    )

pytestmark = pytest.mark.unit

_CLOCK = datetime(2026, 11, 23, tzinfo=UTC)


class FakeTokenSource:
    def access_token(self, principal: Principal, *, required_scopes: Sequence[str]) -> str:
        return "access-token"


class FlakyFind:
    def __init__(self, inner: FixtureWritePlaylistProvider) -> None:
        self._inner = inner
        self.finds = 0

    async def get_my_channel(self, principal: Principal) -> ChannelInfo:
        return await self._inner.get_my_channel(principal)

    async def create_playlist(
        self, principal: Principal, *, title: str, description: str, privacy: str
    ) -> CreatedPlaylist:
        return await self._inner.create_playlist(
            principal, title=title, description=description, privacy=privacy
        )

    async def insert_playlist_item(
        self, principal: Principal, *, playlist_id: str, video_id: str, position: int
    ) -> CreatedItem:
        return await self._inner.insert_playlist_item(
            principal, playlist_id=playlist_id, video_id=video_id, position=position
        )

    async def find_playlists(
        self, principal: Principal, *, title: str, created_after: datetime
    ) -> tuple[PlaylistSummaryInfo, ...]:
        self.finds += 1
        if self.finds == 1:
            raise AppError(ErrorCode.UPSTREAM_ERROR, "transient read", retryable=True)
        return await self._inner.find_playlists(principal, title=title, created_after=created_after)

    async def list_playlist_items(
        self, principal: Principal, playlist_id: str
    ) -> tuple[RemotePlaylistItem, ...]:
        return await self._inner.list_playlist_items(principal, playlist_id)


class AdvanceAfterFirstInsert:
    def __init__(self, inner: FixtureWritePlaylistProvider, clock: FakeClock) -> None:
        self._inner = inner
        self._clock = clock
        self.inserts = 0

    async def get_my_channel(self, principal: Principal) -> ChannelInfo:
        return await self._inner.get_my_channel(principal)

    async def create_playlist(
        self, principal: Principal, *, title: str, description: str, privacy: str
    ) -> CreatedPlaylist:
        return await self._inner.create_playlist(
            principal, title=title, description=description, privacy=privacy
        )

    async def insert_playlist_item(
        self, principal: Principal, *, playlist_id: str, video_id: str, position: int
    ) -> CreatedItem:
        created = await self._inner.insert_playlist_item(
            principal, playlist_id=playlist_id, video_id=video_id, position=position
        )
        self.inserts += 1
        if self.inserts == 1:
            self._clock.advance(120)
        return created

    async def find_playlists(
        self, principal: Principal, *, title: str, created_after: datetime
    ) -> tuple[PlaylistSummaryInfo, ...]:
        return await self._inner.find_playlists(principal, title=title, created_after=created_after)

    async def list_playlist_items(
        self, principal: Principal, playlist_id: str
    ) -> tuple[RemotePlaylistItem, ...]:
        return await self._inner.list_playlist_items(principal, playlist_id)


def _build(
    tmp_path: Path,
    *,
    faults: tuple[Fault, ...] = (),
    write_max_resumes: int = 2,
) -> tuple[
    Principal,
    ApprovedSnapshotCopy,
    FixtureWritePlaylistProvider,
    OperationRepo,
    PlaylistExecutor,
    Reconciler,
    QuotaService,
    FakeClock,
]:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        playlist_writes_enabled=True,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=True,
        write_max_resumes=write_max_resumes,
    )
    engine = get_engine(settings)
    init_db(engine)
    clock = FakeClock(_CLOCK)
    principal = Principal(issuer="https://issuer.example", subject="alice")
    snapshot = ApprovedSnapshotCopy(
        proposal_id="prop-1",
        principal=principal,
        google_sub="gsub-alice",
        channel_id=f"UC_{principal.key[:20]}",
        title="Phase 6 Mix",
        description="Synthetic playlist",
        privacy="private",
        video_ids=("vidA", "vidB"),
        digest="digest-1",
    )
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
                expires_at=datetime(2026, 11, 24, tzinfo=UTC),
            )
        )
    provider = FixtureWritePlaylistProvider(faults=faults)
    service = QuotaService(engine, settings, clock=clock)
    repo = OperationRepo(engine, clock=clock)
    executor = PlaylistExecutor(
        engine=engine,
        settings=settings,
        provider=provider,
        token_source=FakeTokenSource(),
        planner=QuotaPlanner(service),
        limiter=PrincipalLimiter(engine, settings, clock=clock),
        repo=repo,
        clock=clock,
    )
    reconciler = Reconciler(engine=engine, settings=settings, provider=provider, repo=repo)
    return principal, snapshot, provider, repo, executor, reconciler, service, clock


async def test_timeout_after_success_is_adopted_then_resumed(tmp_path: Path) -> None:
    principal, snapshot, provider, repo, executor, reconciler, service, _clock = _build(
        tmp_path,
        faults=(Fault(op="create_playlist", at=1, kind="timeout_after_success"),),
    )
    with pytest.raises(OutcomeUncertainError):
        await executor.execute(principal, snapshot)
    status = repo.find_by_proposal(principal, snapshot.proposal_id)
    assert status is not None
    assert status.state is OperationState.OUTCOME_UNCERTAIN
    assert status.target_playlist_id is None
    with pytest.raises(OutcomeUncertainError):
        await executor.resume(principal, status.operation_id)

    result = await reconciler.reconcile(principal, status.operation_id)
    assert result.outcome is ReconciliationOutcome.CAN_RESUME
    assert result.adopted_playlist_id is not None
    assert result.remaining_positions == (0, 1)

    final = await executor.resume(principal, status.operation_id)
    assert final.state is OperationState.COMPLETED
    assert [item.outcome for item in final.items] == [ItemOutcome.INSERTED, ItemOutcome.INSERTED]
    assert provider.calls["create_playlist"] == 1
    assert provider.calls["insert_playlist_item"] == 2
    assert service.remaining().common_used == 150
    assert final.committed_units == 150
    assert final.resume_count == 1


async def test_zero_playlist_matches_can_resume(tmp_path: Path) -> None:
    principal, snapshot, _provider, repo, _executor, reconciler, _service, _clock = _build(tmp_path)
    created = repo.create(principal, snapshot, planned_units=150, operation_id="op-none")
    repo.update_operation(principal, created.operation_id, state=OperationState.OUTCOME_UNCERTAIN)
    none = await reconciler.reconcile(principal, created.operation_id)
    assert none.outcome is ReconciliationOutcome.CAN_RESUME
    assert none.adopted_playlist_id is None
    assert none.remaining_positions == (0, 1)
    assert repo.get_status(principal, created.operation_id).state is OperationState.RECONCILIATION


async def test_ambiguous_and_lookalike_playlists_stop_without_creating(tmp_path: Path) -> None:
    principal, snapshot, provider, repo, _executor, reconciler, _service, _clock = _build(tmp_path)
    with session_scope(repo._engine) as session:  # type: ignore[attr-defined]
        session.add(
            ProposalRecord(
                proposal_id="prop-2",
                principal_key=principal.key,
                account_ref=snapshot.google_sub,
                target_channel=snapshot.channel_id,
                title=snapshot.title,
                description="other",
                visibility=snapshot.privacy,
                digest="digest-2",
                expires_at=datetime(2026, 11, 24, tzinfo=UTC),
            )
        )
    lookalike_snapshot = ApprovedSnapshotCopy(
        proposal_id="prop-2",
        principal=principal,
        google_sub=snapshot.google_sub,
        channel_id=snapshot.channel_id,
        title=snapshot.title,
        description="other",
        privacy=snapshot.privacy,
        video_ids=("vidA",),
        digest="digest-2",
    )
    operation = repo.create(
        principal, lookalike_snapshot, planned_units=100, operation_id="op-like"
    )
    repo.update_operation(principal, operation.operation_id, state=OperationState.OUTCOME_UNCERTAIN)
    await provider.create_playlist(
        principal,
        title=snapshot.title,
        description=snapshot.description,
        privacy=snapshot.privacy,
    )
    with pytest.raises(ReconciliationAmbiguousError) as exc_info:
        await reconciler.reconcile(principal, operation.operation_id)
    assert exc_info.value.details["match_count"] == 1
    assert repo.get_status(principal, operation.operation_id).target_playlist_id is None

    pair = ApprovedSnapshotCopy(
        proposal_id="prop-3",
        principal=principal,
        google_sub=snapshot.google_sub,
        channel_id=snapshot.channel_id,
        title="Pair",
        description="same",
        privacy="private",
        video_ids=("vidA",),
        digest="digest-3",
    )
    with session_scope(repo._engine) as session:  # type: ignore[attr-defined]
        session.add(
            ProposalRecord(
                proposal_id=pair.proposal_id,
                principal_key=principal.key,
                account_ref=pair.google_sub,
                target_channel=pair.channel_id,
                title=pair.title,
                description=pair.description,
                visibility=pair.privacy,
                digest=pair.digest,
                expires_at=datetime(2026, 11, 24, tzinfo=UTC),
            )
        )
    pair_operation = repo.create(principal, pair, planned_units=100, operation_id="op-pair")
    await provider.create_playlist(
        principal, title=pair.title, description=pair.description, privacy=pair.privacy
    )
    await provider.create_playlist(
        principal, title=pair.title, description=pair.description, privacy=pair.privacy
    )
    with pytest.raises(ReconciliationAmbiguousError) as many:
        await reconciler.reconcile(principal, pair_operation.operation_id)
    assert many.value.details["match_count"] == 2


async def test_retry_transient_read_then_item_reconciliation(tmp_path: Path) -> None:
    principal, snapshot, provider, repo, _executor, _reconciler, _service, _clock = _build(tmp_path)
    created = await provider.create_playlist(
        principal,
        title=snapshot.title,
        description=snapshot.description,
        privacy=snapshot.privacy,
    )
    await provider.insert_playlist_item(
        principal, playlist_id=created.playlist_id, video_id="vidA", position=0
    )
    operation = repo.create(principal, snapshot, planned_units=150, operation_id="op-items")
    repo.journal_intent(principal, operation.operation_id, position=0)
    repo.record_outcome(
        principal,
        operation.operation_id,
        position=0,
        outcome=ItemOutcome.UNCERTAIN,
    )
    repo.update_operation(principal, operation.operation_id, state=OperationState.OUTCOME_UNCERTAIN)
    flaky = FlakyFind(provider)

    async def _noop_sleep(_seconds: float) -> None:
        return None

    reconciler = Reconciler(
        engine=repo._engine,  # type: ignore[attr-defined]
        settings=Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            playlist_writes_enabled=True,
            pol_04_open=True,
            pol_05_open=True,
            pol_08_open=True,
        ),
        provider=flaky,
        repo=repo,
        sleep=_noop_sleep,
    )
    result = await reconciler.reconcile(principal, operation.operation_id)
    assert flaky.finds == 2
    assert result.outcome is ReconciliationOutcome.CAN_RESUME
    assert result.adopted_playlist_id == created.playlist_id
    status = repo.get_status(principal, operation.operation_id)
    assert status.items[0].outcome is ItemOutcome.INSERTED
    assert status.items[0].external_item_id is not None
    assert status.items[1].outcome is ItemOutcome.PENDING
    assert result.remaining_positions == (1,)


async def test_resume_reserves_only_remaining_items(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        playlist_writes_enabled=True,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=True,
        workflow_deadline_seconds=120,
    )
    engine = get_engine(settings)
    init_db(engine)
    clock = FakeClock(_CLOCK)
    principal = Principal(issuer="https://issuer.example", subject="alice")
    snapshot = ApprovedSnapshotCopy(
        proposal_id="prop-1",
        principal=principal,
        google_sub="gsub-alice",
        channel_id=f"UC_{principal.key[:20]}",
        title="Phase 6 Mix",
        description="Synthetic playlist",
        privacy="private",
        video_ids=("vidA", "vidB"),
        digest="digest-1",
    )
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
                expires_at=datetime(2026, 11, 24, tzinfo=UTC),
            )
        )
    inner = FixtureWritePlaylistProvider()
    provider = AdvanceAfterFirstInsert(inner, clock)
    service = QuotaService(engine, settings, clock=clock)
    repo = OperationRepo(engine, clock=clock)
    executor = PlaylistExecutor(
        engine=engine,
        settings=settings,
        provider=provider,
        token_source=FakeTokenSource(),
        planner=QuotaPlanner(service),
        limiter=PrincipalLimiter(engine, settings, clock=clock),
        repo=repo,
        clock=clock,
    )
    with pytest.raises(AppError) as exc_info:
        await executor.execute(principal, snapshot)
    assert exc_info.value.code is ErrorCode.RATE_LIMITED
    partial = repo.find_by_proposal(principal, snapshot.proposal_id)
    assert partial is not None
    assert partial.state is OperationState.PARTIALLY_COMPLETED
    assert partial.items[0].outcome is ItemOutcome.INSERTED
    assert partial.items[1].outcome is ItemOutcome.PENDING
    assert partial.committed_units == 100

    reconciler = Reconciler(engine=engine, settings=settings, provider=provider, repo=repo)
    reconciled = await reconciler.reconcile(principal, partial.operation_id)
    assert reconciled.outcome is ReconciliationOutcome.CAN_RESUME

    final = await executor.resume(principal, partial.operation_id)
    assert final.state is OperationState.COMPLETED
    assert final.committed_units == 150
    assert service.remaining().common_used == 150
    assert inner.calls["insert_playlist_item"] == 2
    assert inner.calls["create_playlist"] == 1


async def test_resume_limit_and_digest_mismatch(tmp_path: Path) -> None:
    principal, snapshot, _provider, repo, executor, _reconciler, _service, _clock = _build(
        tmp_path, write_max_resumes=0
    )
    created = repo.create(principal, snapshot, planned_units=150, operation_id="op-limit")
    with pytest.raises(AppError) as limited:
        await executor.resume(principal, created.operation_id)
    assert limited.value.code is ErrorCode.RATE_LIMITED

    repo.update_operation(principal, created.operation_id, resume_count=0)
    with repo._engine.begin() as conn:  # type: ignore[attr-defined]
        conn.execute(
            text(
                "UPDATE operations SET snapshot_digest = 'tampered' WHERE operation_id = 'op-limit'"
            )
        )
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        playlist_writes_enabled=True,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=True,
        write_max_resumes=2,
    )
    digest_executor = PlaylistExecutor(
        engine=repo._engine,  # type: ignore[attr-defined]
        settings=settings,
        provider=_provider,
        token_source=FakeTokenSource(),
        planner=QuotaPlanner(_service),
        limiter=PrincipalLimiter(repo._engine, settings, clock=_clock),  # type: ignore[arg-type]
        repo=repo,
        clock=_clock,
    )
    with pytest.raises(AppError) as stale:
        await digest_executor.resume(principal, created.operation_id)
    assert stale.value.code is ErrorCode.STALE_APPROVAL
