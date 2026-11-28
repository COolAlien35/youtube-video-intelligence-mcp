"""In-memory fixture implementation of PlaylistWriteProvider for testing (Phase 6).

Supports fault injection via :class:`~yt_intel.provider.write.Fault` to exercise
all failure modes (timeout_before_effect, timeout_after_success, permanent_error,
signup_required, quota_exceeded, invalid_grant) without touching a real API.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.provider.write import (
    ChannelInfo,
    ChannelRequiredError,
    CreatedItem,
    CreatedPlaylist,
    Fault,
    FaultKind,
    PlaylistSummaryInfo,
    RemotePlaylistItem,
)
from yt_intel.security.token_source import ReauthorizationRequiredError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from yt_intel.common.types import Principal

_UTC = timezone.utc


def _now_utc() -> datetime:
    return datetime.now(_UTC)


class FixtureWritePlaylistProvider:
    """In-memory, fault-injectable implementation of :class:`PlaylistWriteProvider`.

    State is tracked per *principal key* so multiple principals can coexist in
    the same test without interference.

    Args:
        principal_sets: Mapping of principal key to set name (accepted for parity
            with the read fixture but unused by this implementation).
        faults: Ordered sequence of :class:`Fault` specifications to inject.
    """

    def __init__(
        self,
        principal_sets: Mapping[str, str] | None = None,
        *,
        faults: Sequence[Fault] = (),
    ) -> None:
        self._faults: tuple[Fault, ...] = tuple(faults)
        # Per-principal state storage
        self._playlists: dict[str, list[dict[str, object]]] = {}
        self._items: dict[str, list[dict[str, object]]] = {}
        # Per-(principal, op) call counter for fault matching (1-based)
        self._op_counts: dict[tuple[str, str], int] = {}
        # Public call counter for test assertions
        self.calls: Counter[str] = Counter()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _principal_playlists(self, key: str) -> list[dict[str, object]]:
        return self._playlists.setdefault(key, [])

    def _principal_items(self, key: str) -> list[dict[str, object]]:
        return self._items.setdefault(key, [])

    def _increment_op(self, principal: Principal, op: str) -> int:
        """Increment and return the 1-based call count for (*principal.key*, *op*)."""
        k = (principal.key, op)
        self._op_counts[k] = self._op_counts.get(k, 0) + 1
        self.calls[op] += 1
        return self._op_counts[k]

    def _resolve_fault(
        self, principal: Principal, op: str, call_index: int
    ) -> FaultKind | None:
        """Return the matching FaultKind or None."""
        for fault in self._faults:
            if fault.op != op:
                continue
            if fault.at == 0 or fault.at == call_index:
                return fault.kind
        return None

    def _raise_for_fault(
        self,
        fault_kind: FaultKind,
        op: str,
        *,
        side_effect_applied: bool = False,
    ) -> None:
        """Raise the appropriate exception for *fault_kind*.

        ``timeout_after_success`` only raises if *side_effect_applied* is True,
        since the caller must apply the side-effect first.
        """
        if fault_kind == "timeout_before_effect":
            raise AppError(
                ErrorCode.UPSTREAM_ERROR,
                f"Simulated upstream timeout before effect on {op}",
                retryable=True,
            )
        if fault_kind == "timeout_after_success":
            if side_effect_applied:
                raise AppError(
                    ErrorCode.UPSTREAM_ERROR,
                    f"Simulated upstream timeout after success on {op}",
                    retryable=True,
                )
            # Side effect not yet applied; treat as timeout_before_effect
            raise AppError(
                ErrorCode.UPSTREAM_ERROR,
                f"Simulated upstream timeout (before effect) on {op}",
                retryable=True,
            )
        if fault_kind == "permanent_error":
            raise AppError(
                ErrorCode.UPSTREAM_ERROR,
                f"Simulated permanent upstream error on {op}",
                retryable=False,
            )
        if fault_kind == "signup_required":
            raise ChannelRequiredError(
                "Simulated youtubeSignupRequired: no channel on this account."
            )
        if fault_kind == "quota_exceeded":
            raise AppError(
                ErrorCode.QUOTA_EXCEEDED,
                f"Simulated quota exceeded on {op}",
                retryable=False,
            )
        if fault_kind == "invalid_grant":
            raise ReauthorizationRequiredError(
                "invalid_grant",
                "Simulated invalid_grant: access token has been revoked.",
            )

    # ------------------------------------------------------------------
    # PlaylistWriteProvider methods
    # ------------------------------------------------------------------

    async def get_my_channel(self, principal: Principal) -> ChannelInfo:
        """Return a synthetic channel for *principal* or raise a fault."""
        op = "get_my_channel"
        idx = self._increment_op(principal, op)
        fault_kind = self._resolve_fault(principal, op, idx)
        if fault_kind is not None:
            # get_my_channel has no side-effect to apply first
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        return ChannelInfo(
            channel_id=f"UC_{principal.key[:20]}",
            title=f"Channel for {principal.subject}",
        )

    async def create_playlist(
        self,
        principal: Principal,
        *,
        title: str,
        description: str,
        privacy: str,
    ) -> CreatedPlaylist:
        """Create a playlist in the fixture store (or raise a fault)."""
        op = "create_playlist"
        idx = self._increment_op(principal, op)
        fault_kind = self._resolve_fault(principal, op, idx)

        if fault_kind == "timeout_before_effect":
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        playlist_id = f"PL_{uuid.uuid4().hex[:20]}"
        created_at = _now_utc()
        entry: dict[str, object] = {
            "playlist_id": playlist_id,
            "title": title,
            "description": description,
            "privacy": privacy,
            "created_at": created_at,
            "principal_key": principal.key,
        }

        if fault_kind == "timeout_after_success":
            # Side-effect first, then raise
            self._principal_playlists(principal.key).append(entry)
            self._raise_for_fault(fault_kind, op, side_effect_applied=True)

        if fault_kind is not None:
            # permanent_error, signup_required, quota_exceeded, invalid_grant
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        self._principal_playlists(principal.key).append(entry)
        return CreatedPlaylist(
            playlist_id=playlist_id,
            title=title,
            privacy=privacy,
            created_at=created_at,
        )

    async def insert_playlist_item(
        self,
        principal: Principal,
        *,
        playlist_id: str,
        video_id: str,
        position: int,
    ) -> CreatedItem:
        """Insert a video item into a playlist (or raise a fault)."""
        op = "insert_playlist_item"
        idx = self._increment_op(principal, op)
        fault_kind = self._resolve_fault(principal, op, idx)

        if fault_kind == "timeout_before_effect":
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        item_id = f"PLI_{uuid.uuid4().hex[:20]}"
        entry: dict[str, object] = {
            "playlist_item_id": item_id,
            "playlist_id": playlist_id,
            "video_id": video_id,
            "position": position,
            "principal_key": principal.key,
        }

        if fault_kind == "timeout_after_success":
            self._principal_items(principal.key).append(entry)
            self._raise_for_fault(fault_kind, op, side_effect_applied=True)

        if fault_kind is not None:
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        self._principal_items(principal.key).append(entry)
        return CreatedItem(
            playlist_item_id=item_id,
            playlist_id=playlist_id,
            video_id=video_id,
            position=position,
        )

    async def find_playlists(
        self,
        principal: Principal,
        *,
        title: str,
        created_after: datetime,
    ) -> tuple[PlaylistSummaryInfo, ...]:
        """Return playlists matching *title* created at or after *created_after*."""
        op = "find_playlists"
        idx = self._increment_op(principal, op)
        fault_kind = self._resolve_fault(principal, op, idx)
        if fault_kind is not None:
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        results: list[PlaylistSummaryInfo] = []
        for entry in self._principal_playlists(principal.key):
            if entry["title"] != title:
                continue
            entry_created: datetime = entry["created_at"]  # type: ignore[assignment]
            if entry_created >= created_after:
                results.append(
                    PlaylistSummaryInfo(
                        playlist_id=str(entry["playlist_id"]),
                        title=str(entry["title"]),
                        description=str(entry.get("description", "")),
                        privacy=str(entry["privacy"]),
                        created_at=entry_created,
                    )
                )
        return tuple(results)

    async def list_playlist_items(
        self,
        principal: Principal,
        playlist_id: str,
    ) -> tuple[RemotePlaylistItem, ...]:
        """Return all items in *playlist_id* for *principal*."""
        op = "list_playlist_items"
        idx = self._increment_op(principal, op)
        fault_kind = self._resolve_fault(principal, op, idx)
        if fault_kind is not None:
            self._raise_for_fault(fault_kind, op, side_effect_applied=False)

        results: list[RemotePlaylistItem] = []
        for entry in self._principal_items(principal.key):
            if entry["playlist_id"] == playlist_id:
                results.append(
                    RemotePlaylistItem(
                        playlist_item_id=str(entry["playlist_item_id"]),
                        video_id=str(entry["video_id"]),
                        position=int(entry["position"]),  # type: ignore[arg-type]
                    )
                )
        return tuple(results)
