"""Read-only reconciliation of an uncertain playlist write against provider state."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, TypeVar

from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.operations.models import (
    ItemOutcome,
    OperationState,
    OutcomeUncertainError,
    ReconciliationAmbiguousError,
    ReconciliationOutcome,
    ReconciliationResult,
)
from yt_intel.operations.repo import OperationRepo
from yt_intel.provider.retry import retry_transient_read

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.engine import Engine

    from yt_intel.common.types import Principal
    from yt_intel.operations.models import ApprovedSnapshotCopy, OperationStatus
    from yt_intel.provider.write import (
        PlaylistSummaryInfo,
        PlaylistWriteProvider,
        RemotePlaylistItem,
    )

logger = logging.getLogger(__name__)
_T = TypeVar("_T")

_TERMINAL = frozenset({OperationState.COMPLETED, OperationState.FAILED})


class Reconciler:
    """Compare a journaled operation with owned playlists and adopt a unique match."""

    def __init__(
        self,
        *,
        engine: Engine,
        settings: object,
        provider: PlaylistWriteProvider,
        repo: OperationRepo | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        from yt_intel.config import Settings

        if not isinstance(settings, Settings):
            raise TypeError("settings must be a Settings instance")
        self._settings = settings
        self._provider = provider
        self._repo = repo if repo is not None else OperationRepo(engine)
        self._sleep = sleep

    async def reconcile(self, principal: Principal, operation_id: str) -> ReconciliationResult:
        """Resolve 0, 1, or many remote playlist matches and update item outcomes.

        Reads are retried. This method never calls a write operation.
        """
        status = self._repo.get_status(principal, operation_id)
        if status.state in _TERMINAL:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Terminal operation cannot be reconciled",
                details={"operation_id": operation_id, "state": status.state.value},
            )
        snapshot = self._repo.load_snapshot(principal, operation_id)
        playlist_id = status.target_playlist_id
        if playlist_id is None:
            found = await self._read(
                lambda: self._provider.find_playlists(
                    principal,
                    title=snapshot.title,
                    created_after=status.created_at,
                )
            )
            exact = tuple(playlist for playlist in found if _exact(playlist, snapshot))
            if len(found) == 0:
                return self._no_playlist(principal, status)
            if len(exact) != 1 or len(found) != 1:
                raise ReconciliationAmbiguousError(operation_id, len(found))
            playlist_id = exact[0].playlist_id
            self._repo.update_operation(
                principal,
                operation_id,
                state=OperationState.RECONCILIATION,
                target_playlist_id=playlist_id,
                playlist_id_set=True,
            )

        if playlist_id is None:
            raise OutcomeUncertainError(operation_id)
        remote_items = await self._read(
            lambda: self._provider.list_playlist_items(principal, playlist_id)
        )
        self._apply_remote_items(principal, operation_id, status, remote_items)
        updated = self._repo.get_status(principal, operation_id)
        outcome, state = _mapped_state(updated)
        self._repo.update_operation(
            principal,
            operation_id,
            state=state,
            error_code=None if state is OperationState.COMPLETED else updated.error_code,
            error_code_set=state is OperationState.COMPLETED,
            mark_completed=state in {OperationState.COMPLETED, OperationState.FAILED},
        )
        remaining = tuple(
            item.position
            for item in self._repo.get_status(principal, operation_id).items
            if item.outcome is ItemOutcome.PENDING
        )
        logger.info(
            "playlist_reconciled",
            extra={"operation_id": operation_id, "outcome": outcome.value},
        )
        return ReconciliationResult(
            outcome=outcome,
            remaining_positions=remaining,
            adopted_playlist_id=playlist_id,
        )

    async def _read(self, fn: Callable[[], Awaitable[_T]]) -> _T:
        return await retry_transient_read(
            fn,
            attempts=self._settings.read_retry_attempts,
            sleep=self._sleep,
        )

    def _no_playlist(self, principal: Principal, status: OperationStatus) -> ReconciliationResult:
        if any(item.outcome is ItemOutcome.INSERTED for item in status.items):
            raise OutcomeUncertainError(status.operation_id)
        for item in status.items:
            if item.outcome in {ItemOutcome.INSERTING, ItemOutcome.UNCERTAIN}:
                self._repo.record_outcome(
                    principal,
                    status.operation_id,
                    position=item.position,
                    outcome=ItemOutcome.PENDING,
                    external_item_id=None,
                    set_external_item_id=True,
                    error_code=None,
                    set_error_code=True,
                )
        self._repo.update_operation(
            principal,
            status.operation_id,
            state=OperationState.RECONCILIATION,
        )
        refreshed = self._repo.get_status(principal, status.operation_id)
        remaining = tuple(
            item.position for item in refreshed.items if item.outcome is ItemOutcome.PENDING
        )
        return ReconciliationResult(
            outcome=ReconciliationOutcome.CAN_RESUME,
            remaining_positions=remaining,
            adopted_playlist_id=None,
        )

    def _apply_remote_items(
        self,
        principal: Principal,
        operation_id: str,
        status: OperationStatus,
        remote_items: tuple[RemotePlaylistItem, ...],
    ) -> None:
        by_video: dict[str, RemotePlaylistItem] = {}
        for remote in remote_items:
            by_video.setdefault(remote.video_id, remote)
        for item in status.items:
            matched = by_video.get(item.video_id)
            if matched is not None:
                self._repo.record_outcome(
                    principal,
                    operation_id,
                    position=item.position,
                    outcome=ItemOutcome.INSERTED,
                    external_item_id=matched.playlist_item_id,
                    set_external_item_id=True,
                    error_code=None,
                    set_error_code=True,
                )
                continue
            if item.outcome is ItemOutcome.FAILED:
                continue
            if item.outcome is not ItemOutcome.PENDING:
                self._repo.record_outcome(
                    principal,
                    operation_id,
                    position=item.position,
                    outcome=ItemOutcome.PENDING,
                    external_item_id=None,
                    set_external_item_id=True,
                    error_code=None,
                    set_error_code=True,
                )


def _exact(playlist: PlaylistSummaryInfo, snapshot: ApprovedSnapshotCopy) -> bool:
    return (
        playlist.title == snapshot.title
        and playlist.description == snapshot.description
        and playlist.privacy == snapshot.privacy
    )


def _mapped_state(status: OperationStatus) -> tuple[ReconciliationOutcome, OperationState]:
    outcomes = [item.outcome for item in status.items]
    if status.target_playlist_id is not None and all(
        outcome is ItemOutcome.INSERTED for outcome in outcomes
    ):
        return ReconciliationOutcome.COMPLETED, OperationState.COMPLETED
    if any(outcome is ItemOutcome.PENDING for outcome in outcomes):
        return ReconciliationOutcome.CAN_RESUME, OperationState.RECONCILIATION
    if any(outcome is ItemOutcome.FAILED for outcome in outcomes):
        if status.target_playlist_id is not None and any(
            outcome is ItemOutcome.INSERTED for outcome in outcomes
        ):
            return ReconciliationOutcome.PARTIAL, OperationState.PARTIALLY_COMPLETED
        return ReconciliationOutcome.FAILED, OperationState.FAILED
    if any(outcome is ItemOutcome.UNCERTAIN for outcome in outcomes):
        return ReconciliationOutcome.CAN_RESUME, OperationState.OUTCOME_UNCERTAIN
    return ReconciliationOutcome.CAN_RESUME, OperationState.RECONCILIATION
