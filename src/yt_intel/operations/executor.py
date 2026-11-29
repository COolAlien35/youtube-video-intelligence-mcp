"""Execute and resume an approved playlist write with journaling and quota settlement."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Protocol

from yt_intel.common.clock import SystemClock
from yt_intel.common.errors import AppError, ErrorCode, PolicyGateClosedError
from yt_intel.operations.models import (
    ItemOutcome,
    OperationState,
    OutcomeUncertainError,
    estimate_write_units,
    per_workflow_common_cap,
)
from yt_intel.operations.repo import OperationRepo
from yt_intel.provider.write import (
    YOUTUBE_WRITE_SCOPE,
    ChannelRequiredError,
    WriteScopeRequiredError,
)
from yt_intel.quota import QuotaPlan, QuotaPlanner
from yt_intel.security.token_source import ReauthorizationRequiredError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.engine import Engine

    from yt_intel.common.clock import Clock
    from yt_intel.common.types import Principal
    from yt_intel.operations.models import (
        ApprovedSnapshotSpec,
        OperationStatus,
        ProposalTransitioner,
    )
    from yt_intel.provider.write import PlaylistWriteProvider
    from yt_intel.quota.limits import PrincipalLimiter
    from yt_intel.quota.preflight import Reservation

logger = logging.getLogger(__name__)

_WRITE_UNITS = 50
_RESUMABLE_STATES = frozenset(
    {
        OperationState.CREATING,
        OperationState.PARTIALLY_COMPLETED,
        OperationState.RECONCILIATION,
    }
)


class AccessTokenSource(Protocol):
    """Structural token source. Production code passes :class:`TokenSource`."""

    def access_token(self, principal: Principal, *, required_scopes: Sequence[str]) -> str:
        """Return an access token that includes *required_scopes*."""
        ...


class PlaylistExecutor:
    """Turn an approved snapshot into a YouTube playlist, one journaled write at a time."""

    def __init__(
        self,
        *,
        engine: Engine,
        settings: object,
        provider: PlaylistWriteProvider,
        token_source: AccessTokenSource,
        planner: QuotaPlanner,
        limiter: PrincipalLimiter,
        repo: OperationRepo | None = None,
        clock: Clock | None = None,
        proposals: ProposalTransitioner | None = None,
    ) -> None:
        from yt_intel.config import Settings

        if not isinstance(settings, Settings):
            raise TypeError("settings must be a Settings instance")
        self._settings = settings
        self._provider = provider
        self._tokens = token_source
        self._planner = planner
        self._limiter = limiter
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._proposals = proposals
        self._repo = repo if repo is not None else OperationRepo(engine, clock=self._clock)

    async def execute(
        self, principal: Principal, approved: ApprovedSnapshotSpec
    ) -> OperationStatus:
        """Create the approved playlist and insert every video, or persist a partial outcome."""
        self._require_gates()
        self._require_write_scope(principal)
        if approved.principal.key != principal.key:
            raise AppError(ErrorCode.FORBIDDEN, "Snapshot principal does not match caller")
        self._validate_shape(approved)
        planned = estimate_write_units(len(approved.video_ids))
        self._require_workflow_cap(planned)
        existing = self._repo.find_by_proposal(principal, approved.proposal_id)
        if existing is not None:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "An operation already exists for this proposal",
                details={"operation_id": existing.operation_id},
            )

        operation_id = uuid.uuid4().hex
        attempted = [0]
        reservation: Reservation | None = None
        created = False
        settled = False
        with self._limiter.acquire_workflow(principal, workflow_id=operation_id):
            started = self._clock.now()
            try:
                reservation = self._planner.reserve(
                    principal,
                    QuotaPlan(common_units=planned),
                    workflow_id=operation_id,
                )
                channel = await self._provider.get_my_channel(principal)
                if channel.channel_id != approved.channel_id:
                    raise AppError(
                        ErrorCode.FORBIDDEN,
                        "Approved channel does not match the connected YouTube channel",
                    )
                self._repo.create(
                    principal,
                    approved,
                    planned_units=planned,
                    operation_id=operation_id,
                )
                created = True
                self._transition(
                    principal, approved.proposal_id, expected="Approved", to="Creating"
                )
                deadline_at = started + timedelta(seconds=self._settings.workflow_deadline_seconds)
                status = await self._run_writes(
                    principal,
                    approved,
                    operation_id,
                    deadline_at=deadline_at,
                    attempted=attempted,
                    create_playlist=True,
                    positions=tuple(range(len(approved.video_ids))),
                )
                self._settle(principal, operation_id, reservation, attempted, created)
                settled = True
                status = self._repo.get_status(principal, operation_id)
                if status.state is OperationState.COMPLETED:
                    self._transition(
                        principal,
                        approved.proposal_id,
                        expected="Creating",
                        to="Completed",
                        best_effort=True,
                    )
                return status
            finally:
                if not settled:
                    self._settle(principal, operation_id, reservation, attempted, created)

    async def resume(self, principal: Principal, operation_id: str) -> OperationStatus:
        """Continue pending items after reconciliation, reserving only the remaining writes."""
        self._require_gates()
        self._require_write_scope(principal)
        status = self._repo.get_status(principal, operation_id)
        self._require_resumable(status)
        snapshot = self._repo.load_snapshot(principal, operation_id)
        pending = tuple(
            item.position for item in status.items if item.outcome is ItemOutcome.PENDING
        )
        need_playlist = status.target_playlist_id is None
        planned = (_WRITE_UNITS if need_playlist else 0) + _WRITE_UNITS * len(pending)
        if planned == 0:
            return self._finish_if_complete(principal, operation_id)
        self._require_workflow_cap(planned)

        workflow_id = uuid.uuid4().hex
        attempted = [0]
        reservation: Reservation | None = None
        settled = False
        with self._limiter.acquire_workflow(principal, workflow_id=workflow_id):
            started = self._clock.now()
            try:
                reservation = self._planner.reserve(
                    principal,
                    QuotaPlan(common_units=planned),
                    workflow_id=workflow_id,
                )
                channel = await self._provider.get_my_channel(principal)
                if channel.channel_id != snapshot.channel_id:
                    raise AppError(
                        ErrorCode.FORBIDDEN,
                        "Approved channel does not match the connected YouTube channel",
                        details={"operation_id": operation_id},
                    )
                self._repo.update_operation(
                    principal,
                    operation_id,
                    resume_count=status.resume_count + 1,
                )
                deadline_at = started + timedelta(seconds=self._settings.workflow_deadline_seconds)
                resumed = await self._run_writes(
                    principal,
                    snapshot,
                    operation_id,
                    deadline_at=deadline_at,
                    attempted=attempted,
                    create_playlist=need_playlist,
                    positions=pending,
                )
                self._settle(principal, operation_id, reservation, attempted, True)
                settled = True
                if resumed.state is OperationState.COMPLETED:
                    self._transition(
                        principal,
                        snapshot.proposal_id,
                        expected="Creating",
                        to="Completed",
                        best_effort=True,
                    )
                return self._repo.get_status(principal, operation_id)
            finally:
                if not settled:
                    self._settle(principal, operation_id, reservation, attempted, True)

    async def _run_writes(
        self,
        principal: Principal,
        snapshot: ApprovedSnapshotSpec,
        operation_id: str,
        *,
        deadline_at: datetime,
        attempted: list[int],
        create_playlist: bool,
        positions: tuple[int, ...],
    ) -> OperationStatus:
        if create_playlist:
            self._ensure_time(principal, operation_id, deadline_at)
            attempted[0] += 1
            try:
                created = await self._provider.create_playlist(
                    principal,
                    title=snapshot.title,
                    description=snapshot.description,
                    privacy=snapshot.privacy,
                )
            except Exception as exc:
                self._fail_create(principal, operation_id, exc)
                raise
            self._repo.update_operation(
                principal,
                operation_id,
                state=OperationState.CREATING,
                target_playlist_id=created.playlist_id,
                playlist_id_set=True,
                error_code=None,
                error_code_set=True,
            )

        for position in positions:
            self._ensure_time(principal, operation_id, deadline_at)
            self._repo.journal_intent(principal, operation_id, position=position)
            playlist_id = self._repo.get_status(principal, operation_id).target_playlist_id
            if playlist_id is None:
                raise OutcomeUncertainError(operation_id)
            attempted[0] += 1
            try:
                inserted = await self._provider.insert_playlist_item(
                    principal,
                    playlist_id=playlist_id,
                    video_id=snapshot.video_ids[position],
                    position=position,
                )
            except Exception as exc:
                self._fail_item(principal, operation_id, position, exc)
                raise
            self._repo.record_outcome(
                principal,
                operation_id,
                position=position,
                outcome=ItemOutcome.INSERTED,
                external_item_id=inserted.playlist_item_id,
                set_external_item_id=True,
                error_code=None,
                set_error_code=True,
            )
        return self._finish_if_complete(principal, operation_id)

    def _finish_if_complete(self, principal: Principal, operation_id: str) -> OperationStatus:
        status = self._repo.get_status(principal, operation_id)
        state = _rollup(status)
        return self._repo.update_operation(
            principal,
            operation_id,
            state=state,
            error_code=None if state is OperationState.COMPLETED else status.error_code,
            error_code_set=state is OperationState.COMPLETED,
            mark_completed=state in {OperationState.COMPLETED, OperationState.FAILED},
        )

    def _ensure_time(self, principal: Principal, operation_id: str, deadline_at: datetime) -> None:
        if self._clock.now() < deadline_at:
            return
        status = self._repo.get_status(principal, operation_id)
        inserted = any(item.outcome is ItemOutcome.INSERTED for item in status.items)
        if status.target_playlist_id is not None or inserted:
            state = OperationState.PARTIALLY_COMPLETED
            mark_completed = False
        else:
            state = OperationState.FAILED
            mark_completed = True
        self._repo.update_operation(
            principal,
            operation_id,
            state=state,
            error_code=ErrorCode.RATE_LIMITED.value,
            error_code_set=True,
            mark_completed=mark_completed,
        )
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Workflow deadline exceeded",
            details={"operation_id": operation_id},
            retryable=True,
        )

    def _fail_create(self, principal: Principal, operation_id: str, exc: Exception) -> None:
        state, code, mark_completed, uncertain = _classify_operation_error(exc)
        self._repo.update_operation(
            principal,
            operation_id,
            state=state,
            error_code=code,
            error_code_set=True,
            mark_completed=mark_completed,
        )
        if uncertain:
            logger.warning("playlist_write_uncertain", extra={"operation_id": operation_id})
            raise OutcomeUncertainError(operation_id) from exc

    def _fail_item(
        self,
        principal: Principal,
        operation_id: str,
        position: int,
        exc: Exception,
    ) -> None:
        _state, code, mark_completed, uncertain = _classify_operation_error(exc)
        self._repo.record_outcome(
            principal,
            operation_id,
            position=position,
            outcome=ItemOutcome.UNCERTAIN if uncertain else ItemOutcome.FAILED,
            error_code=code,
            set_error_code=True,
        )
        if uncertain:
            state = OperationState.OUTCOME_UNCERTAIN
            mark_completed = False
        elif _keeps_partial(exc):
            current = self._repo.get_status(principal, operation_id)
            if current.target_playlist_id is not None:
                state = OperationState.PARTIALLY_COMPLETED
                mark_completed = False
            else:
                state = OperationState.FAILED
                mark_completed = True
        else:
            state = OperationState.FAILED
            mark_completed = True
        self._repo.update_operation(
            principal,
            operation_id,
            state=state,
            error_code=code,
            error_code_set=True,
            mark_completed=mark_completed,
        )
        if uncertain:
            logger.warning("playlist_write_uncertain", extra={"operation_id": operation_id})
            raise OutcomeUncertainError(operation_id) from exc

    def _settle(
        self,
        principal: Principal,
        operation_id: str,
        reservation: Reservation | None,
        attempted: list[int],
        operation_exists: bool,
    ) -> None:
        if reservation is not None:
            reservation.commit(QuotaPlan(common_units=_WRITE_UNITS * attempted[0]))
        if operation_exists:
            current = self._repo.get_status(principal, operation_id)
            self._repo.update_operation(
                principal,
                operation_id,
                committed_units=current.committed_units + _WRITE_UNITS * attempted[0],
            )

    def _require_resumable(self, status: OperationStatus) -> None:
        if status.state is OperationState.OUTCOME_UNCERTAIN or any(
            item.outcome is ItemOutcome.UNCERTAIN for item in status.items
        ):
            raise OutcomeUncertainError(status.operation_id)
        if status.state not in _RESUMABLE_STATES:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Operation cannot be resumed",
                details={"operation_id": status.operation_id, "state": status.state.value},
            )
        if status.resume_count >= self._settings.write_max_resumes:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                "Write resume limit reached",
                details={
                    "operation_id": status.operation_id,
                    "resume_count": status.resume_count,
                },
                retryable=False,
            )

    def _require_gates(self) -> None:
        settings = self._settings
        if not (
            settings.playlist_writes_enabled
            and settings.pol_04_open
            and settings.pol_05_open
            and settings.pol_08_open
        ):
            raise PolicyGateClosedError()

    def _require_write_scope(self, principal: Principal) -> None:
        try:
            self._tokens.access_token(principal, required_scopes=(YOUTUBE_WRITE_SCOPE,))
        except ReauthorizationRequiredError as exc:
            if exc.reason == "insufficient_scope":
                raise WriteScopeRequiredError() from exc
            raise

    def _require_workflow_cap(self, planned: int) -> None:
        cap = per_workflow_common_cap(self._settings.quota_common_daily_cap)
        if planned > cap:
            raise AppError(
                ErrorCode.QUOTA_EXCEEDED,
                "Playlist write exceeds the per-workflow quota cap",
                details={"planned_units": planned, "workflow_cap": cap},
                retryable=False,
            )

    def _validate_shape(self, approved: ApprovedSnapshotSpec) -> None:
        count = len(approved.video_ids)
        if count > self._settings.max_playlist_items:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Playlist exceeds max_playlist_items",
                details={"max_playlist_items": self._settings.max_playlist_items, "count": count},
            )

    def _transition(
        self,
        principal: Principal,
        proposal_id: str,
        *,
        expected: str,
        to: str,
        best_effort: bool = False,
    ) -> None:
        if self._proposals is None:
            return
        try:
            self._proposals.transition(principal, proposal_id, expected=expected, to=to)
        except Exception:
            logger.warning(
                "proposal_transition_failed",
                extra={"proposal_id": proposal_id, "to": to},
            )
            if not best_effort:
                raise


def _keeps_partial(exc: Exception) -> bool:
    """Item failures leave a created playlist resumable. Auth and channel errors do not."""
    if isinstance(exc, ChannelRequiredError | ReauthorizationRequiredError):
        return False
    auth_failure = isinstance(exc, AppError) and exc.code in {
        ErrorCode.AUTH_REQUIRED,
        ErrorCode.AUTH_EXPIRED_OR_REVOKED,
        ErrorCode.CHANNEL_REQUIRED,
    }
    return not auth_failure


def _classify_operation_error(exc: Exception) -> tuple[OperationState, str, bool, bool]:
    """Return state, error code, whether to stamp completed_at, and uncertainty."""
    if isinstance(exc, AppError) and not (exc.code is ErrorCode.UPSTREAM_ERROR and exc.retryable):
        return OperationState.FAILED, exc.code.value, True, False
    return OperationState.OUTCOME_UNCERTAIN, ErrorCode.WRITE_UNCERTAIN.value, False, True


def _rollup(status: OperationStatus) -> OperationState:
    outcomes = {item.outcome for item in status.items}
    if status.target_playlist_id is not None and (
        not outcomes or outcomes <= {ItemOutcome.INSERTED}
    ):
        return OperationState.COMPLETED
    if ItemOutcome.UNCERTAIN in outcomes:
        return OperationState.OUTCOME_UNCERTAIN
    if ItemOutcome.PENDING in outcomes or ItemOutcome.INSERTING in outcomes:
        if status.target_playlist_id is None:
            return OperationState.CREATING
        return OperationState.PARTIALLY_COMPLETED
    if ItemOutcome.FAILED in outcomes and status.target_playlist_id is not None:
        return OperationState.PARTIALLY_COMPLETED
    if ItemOutcome.FAILED in outcomes:
        return OperationState.FAILED
    return status.state
