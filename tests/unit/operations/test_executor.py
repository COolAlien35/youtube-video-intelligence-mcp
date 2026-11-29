"""Unit tests for PlaylistExecutor gates, quota, and failure classification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, FakeClock, Principal
from yt_intel.common.errors import PolicyGateClosedError
from yt_intel.config import Settings
from yt_intel.operations.executor import PlaylistExecutor
from yt_intel.operations.models import (
    ApprovedSnapshotCopy,
    ItemOutcome,
    OperationState,
    per_workflow_common_cap,
)
from yt_intel.operations.repo import OperationRepo
from yt_intel.provider.write import ChannelRequiredError, Fault, WriteScopeRequiredError
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import QuotaPlan, QuotaPlanner, QuotaService
from yt_intel.quota.limits import PrincipalLimiter
from yt_intel.security.token_source import ReauthorizationRequiredError
from yt_intel.storage import ProposalRecord, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from sqlalchemy.engine import Engine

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
    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason
        self.calls = 0

    def access_token(self, principal: Principal, *, required_scopes: Sequence[str]) -> str:
        self.calls += 1
        if self.reason == "insufficient_scope":
            raise ReauthorizationRequiredError("insufficient_scope")
        if self.reason == "invalid_grant":
            raise ReauthorizationRequiredError("invalid_grant")
        return "access-token"


class AdvanceOnChannel:
    """Advance the test clock while resolving the channel so the deadline elapses."""

    def __init__(self, inner: FixtureWritePlaylistProvider, clock: FakeClock, seconds: int) -> None:
        self._inner = inner
        self._clock = clock
        self._seconds = seconds

    async def get_my_channel(self, principal: Principal) -> ChannelInfo:
        info = await self._inner.get_my_channel(principal)
        self._clock.advance(self._seconds)
        return info

    async def create_playlist(
        self,
        principal: Principal,
        *,
        title: str,
        description: str,
        privacy: str,
    ) -> CreatedPlaylist:
        return await self._inner.create_playlist(
            principal, title=title, description=description, privacy=privacy
        )

    async def insert_playlist_item(
        self,
        principal: Principal,
        *,
        playlist_id: str,
        video_id: str,
        position: int,
    ) -> CreatedItem:
        return await self._inner.insert_playlist_item(
            principal, playlist_id=playlist_id, video_id=video_id, position=position
        )

    async def find_playlists(
        self,
        principal: Principal,
        *,
        title: str,
        created_after: datetime,
    ) -> tuple[PlaylistSummaryInfo, ...]:
        return await self._inner.find_playlists(principal, title=title, created_after=created_after)

    async def list_playlist_items(
        self, principal: Principal, playlist_id: str
    ) -> tuple[RemotePlaylistItem, ...]:
        return await self._inner.list_playlist_items(principal, playlist_id)


@dataclass
class World:
    engine: Engine
    clock: FakeClock
    service: QuotaService
    repo: OperationRepo
    executor: PlaylistExecutor
    provider: FixtureWritePlaylistProvider
    tokens: FakeTokenSource
    principal: Principal
    snapshot: ApprovedSnapshotCopy


def _world(
    tmp_path: Path,
    *,
    videos: tuple[str, ...] = ("vidA", "vidB"),
    faults: tuple[Fault, ...] = (),
    reauth_reason: str | None = None,
    channel_id: str | None = None,
    playlist_writes_enabled: bool = True,
    pol_08_open: bool = True,
    common_cap: int = 2000,
    deadline_seconds: int = 120,
    advance_channel_by: int | None = None,
) -> World:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        playlist_writes_enabled=playlist_writes_enabled,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=pol_08_open,
        quota_common_daily_cap=common_cap,
        workflow_deadline_seconds=deadline_seconds,
    )
    engine = get_engine(settings)
    init_db(engine)
    clock = FakeClock(_CLOCK)
    principal = Principal(issuer="https://issuer.example", subject="alice")
    resolved_channel = channel_id or f"UC_{principal.key[:20]}"
    snapshot = ApprovedSnapshotCopy(
        proposal_id="prop-1",
        principal=principal,
        google_sub="gsub-alice",
        channel_id=resolved_channel,
        title="Phase 6 Mix",
        description="Synthetic playlist",
        privacy="private",
        video_ids=videos,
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
    inner = FixtureWritePlaylistProvider(faults=faults)
    wrapped: AdvanceOnChannel | FixtureWritePlaylistProvider
    if advance_channel_by is None:
        wrapped = inner
    else:
        wrapped = AdvanceOnChannel(inner, clock, advance_channel_by)
    service = QuotaService(engine, settings, clock=clock)
    repo = OperationRepo(engine, clock=clock)
    executor = PlaylistExecutor(
        engine=engine,
        settings=settings,
        provider=wrapped,
        token_source=FakeTokenSource(reauth_reason),
        planner=QuotaPlanner(service),
        limiter=PrincipalLimiter(engine, settings, clock=clock),
        repo=repo,
        clock=clock,
    )
    return World(
        engine=engine,
        clock=clock,
        service=service,
        repo=repo,
        executor=executor,
        provider=inner,
        tokens=executor._tokens,  # type: ignore[attr-defined]
        principal=principal,
        snapshot=snapshot,
    )


async def test_execute_happy_path_commits_attempted_units(tmp_path: Path) -> None:
    world = _world(tmp_path)
    status = await world.executor.execute(world.principal, world.snapshot)
    assert status.state is OperationState.COMPLETED
    assert status.target_playlist_id is not None
    assert [item.outcome for item in status.items] == [ItemOutcome.INSERTED, ItemOutcome.INSERTED]
    assert status.committed_units == 150
    assert world.service.remaining().common_used == 150
    assert world.provider.calls["create_playlist"] == 1
    assert world.provider.calls["insert_playlist_item"] == 2


async def test_execute_demo_d_over_budget_stops_before_provider(tmp_path: Path) -> None:
    """Ten items cost 550 units, above the 400-unit workflow cap on a 2,000 daily budget."""
    videos = tuple(f"vid{index}" for index in range(10))
    world = _world(tmp_path, videos=videos)
    assert per_workflow_common_cap(2000) == 400
    with pytest.raises(AppError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.code is ErrorCode.QUOTA_EXCEEDED
    assert exc_info.value.retryable is False
    assert exc_info.value.details["planned_units"] == 550
    assert world.provider.calls["get_my_channel"] == 0
    assert world.provider.calls["create_playlist"] == 0
    assert world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id) is None
    assert world.service.remaining().common_used == 0


async def test_execute_rejects_when_shared_daily_quota_is_exhausted(tmp_path: Path) -> None:
    world = _world(tmp_path)
    reserved = QuotaPlanner(world.service).reserve(
        world.principal, QuotaPlan(common_units=1900), workflow_id="fill"
    )
    reserved.commit(QuotaPlan(common_units=1900))
    with pytest.raises(AppError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.code is ErrorCode.QUOTA_EXCEEDED
    assert exc_info.value.retryable is True
    assert world.provider.calls["create_playlist"] == 0
    assert world.service.remaining().common_used == 1900


async def test_execute_demo_c_missing_channel(tmp_path: Path) -> None:
    world = _world(
        tmp_path,
        faults=(Fault(op="get_my_channel", at=1, kind="signup_required"),),
    )
    with pytest.raises(ChannelRequiredError):
        await world.executor.execute(world.principal, world.snapshot)
    assert world.provider.calls["create_playlist"] == 0
    assert world.service.remaining().common_used == 0
    assert world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id) is None


async def test_execute_missing_scope_and_closed_gate(tmp_path: Path) -> None:
    missing_scope = _world(tmp_path / "scope", reauth_reason="insufficient_scope")
    with pytest.raises(WriteScopeRequiredError):
        await missing_scope.executor.execute(missing_scope.principal, missing_scope.snapshot)
    assert missing_scope.provider.calls["get_my_channel"] == 0

    closed = _world(tmp_path / "gate", playlist_writes_enabled=False)
    with pytest.raises(PolicyGateClosedError):
        await closed.executor.execute(closed.principal, closed.snapshot)
    assert closed.tokens.calls == 0


async def test_execute_invalid_grant_commits_the_attempted_create(tmp_path: Path) -> None:
    world = _world(tmp_path, faults=(Fault(op="create_playlist", at=1, kind="invalid_grant"),))
    with pytest.raises(ReauthorizationRequiredError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.reason == "invalid_grant"
    status = world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id)
    assert status is not None
    assert status.state is OperationState.FAILED
    assert status.error_code == ErrorCode.AUTH_EXPIRED_OR_REVOKED.value
    assert status.committed_units == 50
    assert world.service.remaining().common_used == 50
    assert world.provider.calls["insert_playlist_item"] == 0


async def test_execute_permanent_item_failure_keeps_playlist_partial(tmp_path: Path) -> None:
    world = _world(
        tmp_path,
        faults=(Fault(op="insert_playlist_item", at=1, kind="permanent_error"),),
    )
    with pytest.raises(AppError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.code is ErrorCode.UPSTREAM_ERROR
    assert exc_info.value.retryable is False
    status = world.repo.get_status(
        world.principal,
        world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id).operation_id,  # type: ignore[union-attr]
    )
    assert status.state is OperationState.PARTIALLY_COMPLETED
    assert status.target_playlist_id is not None
    assert status.items[0].outcome is ItemOutcome.FAILED
    assert status.items[1].outcome is ItemOutcome.PENDING
    assert status.committed_units == 100
    assert world.provider.calls["insert_playlist_item"] == 1


async def test_execute_channel_mismatch_does_not_create_a_playlist(tmp_path: Path) -> None:
    world = _world(tmp_path, channel_id="UC_other")
    with pytest.raises(AppError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.code is ErrorCode.FORBIDDEN
    assert world.provider.calls["create_playlist"] == 0
    assert world.service.remaining().common_used == 0
    assert world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id) is None


async def test_execute_deadline_expiry_fails_before_writes(tmp_path: Path) -> None:
    world = _world(tmp_path, advance_channel_by=120)
    with pytest.raises(AppError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.code is ErrorCode.RATE_LIMITED
    status = world.repo.find_by_proposal(world.principal, world.snapshot.proposal_id)
    assert status is not None
    assert status.state is OperationState.FAILED
    assert status.error_code == ErrorCode.RATE_LIMITED.value
    assert status.committed_units == 0
    assert world.provider.calls["create_playlist"] == 0


async def test_duplicate_execute_does_not_create_a_second_playlist(tmp_path: Path) -> None:
    world = _world(tmp_path)
    first = await world.executor.execute(world.principal, world.snapshot)
    with pytest.raises(AppError) as exc_info:
        await world.executor.execute(world.principal, world.snapshot)
    assert exc_info.value.code is ErrorCode.INVALID_INPUT
    assert exc_info.value.details["operation_id"] == first.operation_id
    assert world.provider.calls["create_playlist"] == 1
    assert world.service.remaining().common_used == 150


async def test_closed_pol_08_rejects_before_token_use(tmp_path: Path) -> None:
    world = _world(tmp_path, pol_08_open=False)
    with pytest.raises(PolicyGateClosedError):
        await world.executor.execute(world.principal, world.snapshot)
    assert world.tokens.calls == 0
