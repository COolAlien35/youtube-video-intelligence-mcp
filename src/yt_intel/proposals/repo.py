"""Principal-scoped proposal and approval repository with atomic transitions."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import delete, select, text, update

from yt_intel.common.clock import Clock, SystemClock
from yt_intel.common.errors import (
    ApprovalInvalidError,
    InvalidTransitionError,
    ProposalExpiredError,
    ProposalNotFoundError,
)
from yt_intel.common.oauth_util import constant_time_equals
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals.snapshot import ApprovedSnapshot, ProposalSnapshot, digest
from yt_intel.proposals.states import ALLOWED_TRANSITIONS, TERMINAL_STATES, ProposalState
from yt_intel.storage import session_scope
from yt_intel.storage.models import ApprovalRecord, ProposalItemRecord, ProposalRecord
from yt_intel.storage.scoped import ScopedSession

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from yt_intel.common import Principal

DEFAULT_APPROVAL_TTL_SECONDS = 300


@dataclass(frozen=True)
class ApprovalHandle:
    """Single-use, time-limited approval handle returned to the MRTR round-trip."""

    handle: str
    expires_at: datetime


@dataclass(frozen=True)
class Proposal:
    """Stored proposal record paired with its immutable snapshot."""

    proposal_id: str
    principal_key: str
    state: ProposalState
    snapshot: ProposalSnapshot
    digest: str
    warnings: tuple[str, ...]
    expires_at: datetime
    created_at: datetime
    runtimes: tuple[int | None, ...] = ()

    @property
    def total_runtime_seconds(self) -> int:
        return sum(runtime for runtime in self.runtimes if runtime is not None)


def _normalize_state(value: ProposalState | str) -> ProposalState:
    if isinstance(value, ProposalState):
        return value
    return ProposalState(value.strip().upper().replace(" ", "_"))


def _hash_handle(raw_handle: str) -> str:
    return hashlib.sha256(raw_handle.encode("utf-8")).hexdigest()


def _serialize_constraints(constraints: PlaylistConstraints) -> str:
    return json.dumps(asdict(constraints), sort_keys=True, separators=(",", ":"))


def _deserialize_constraints(raw: str) -> PlaylistConstraints:
    data = json.loads(raw)
    return PlaylistConstraints(
        topic=data["topic"],
        max_total_seconds=data["max_total_seconds"],
        max_video_seconds=data.get("max_video_seconds"),
        language=data.get("language"),
        max_items=data.get("max_items", 10),
        privacy=data.get("privacy", "private"),
    )


def _as_utc(value: datetime) -> datetime:
    from datetime import UTC

    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class ProposalRepo:
    """SQLite-backed proposal and single-use approval repository."""

    def __init__(
        self,
        engine: Engine,
        *,
        clock: Clock | None = None,
        approval_ttl_seconds: int = DEFAULT_APPROVAL_TTL_SECONDS,
    ) -> None:
        self._engine = engine
        self._clock: Clock = clock or SystemClock()
        self._ttl_seconds = approval_ttl_seconds

    def _load_proposal(
        self, scoped: ScopedSession, proposal_id: str, *, now: datetime
    ) -> tuple[ProposalRecord, ProposalSnapshot, tuple[int | None, ...]]:
        row = scoped.scalar_one_or_none(
            scoped.select(ProposalRecord).where(ProposalRecord.proposal_id == proposal_id)
        )
        if row is None:
            raise ProposalNotFoundError()
        items = list(
            scoped.scalars(
                scoped.select(ProposalItemRecord)
                .where(ProposalItemRecord.proposal_id == proposal_id)
                .order_by(ProposalItemRecord.position.asc())
            )
        )
        constraints = _deserialize_constraints(row.constraints_json)
        snapshot = ProposalSnapshot(
            title=row.title,
            description=row.description,
            privacy=row.visibility,
            video_ids=tuple(item.canonical_video_id for item in items),
            constraints=constraints,
            channel_id=row.target_channel,
            google_sub=row.account_ref,
        )
        if (
            row.state in {ProposalState.PROPOSED.value, ProposalState.APPROVED.value}
            and _as_utc(row.expires_at) <= now
        ):
            row.state = ProposalState.EXPIRED.value
            scoped.flush()
        return row, snapshot, tuple(item.runtime_seconds for item in items)

    def _to_view(
        self, row: ProposalRecord, snapshot: ProposalSnapshot, runtimes: tuple[int | None, ...]
    ) -> Proposal:
        return Proposal(
            proposal_id=row.proposal_id,
            principal_key=row.principal_key,
            state=ProposalState(row.state),
            snapshot=snapshot,
            digest=row.digest,
            warnings=(),
            expires_at=_as_utc(row.expires_at),
            created_at=_as_utc(row.created_at),
            runtimes=runtimes,
        )

    def create_draft(
        self,
        principal: Principal,
        snapshot: ProposalSnapshot,
        warnings: Sequence[str] = (),
        *,
        proposal_id: str | None = None,
        runtimes: Sequence[int | None] | None = None,
    ) -> Proposal:
        """Persist a new ``PROPOSED`` draft and its ordered video items."""
        now = self._clock.now()
        expires_at = now + timedelta(seconds=self._ttl_seconds)
        pid = proposal_id or f"prop_{uuid4().hex[:16]}"
        snap_digest = digest(principal.key, snapshot)
        item_runtimes = tuple(
            runtimes[idx] if runtimes is not None and idx < len(runtimes) else None
            for idx in range(len(snapshot.video_ids))
        )
        with session_scope(self._engine) as session:
            scoped = ScopedSession(session, principal)
            row = ProposalRecord(
                proposal_id=pid,
                principal_key=principal.key,
                account_ref=snapshot.google_sub,
                target_channel=snapshot.channel_id,
                title=snapshot.title,
                description=snapshot.description,
                visibility=snapshot.privacy,
                constraints_json=_serialize_constraints(snapshot.constraints),
                digest=snap_digest,
                state=ProposalState.PROPOSED.value,
                expires_at=expires_at,
                created_at=now,
            )
            scoped.add(row)
            scoped.flush()
            for idx, (vid, runtime) in enumerate(
                zip(snapshot.video_ids, item_runtimes, strict=True)
            ):
                scoped.add(
                    ProposalItemRecord(
                        principal_key=principal.key,
                        proposal_id=pid,
                        position=idx,
                        canonical_video_id=vid,
                        runtime_seconds=runtime,
                    )
                )
            scoped.flush()
        return Proposal(
            proposal_id=pid,
            principal_key=principal.key,
            state=ProposalState.PROPOSED,
            snapshot=snapshot,
            digest=snap_digest,
            warnings=tuple(warnings),
            expires_at=expires_at,
            created_at=now,
            runtimes=item_runtimes,
        )

    def get(self, principal: Principal, proposal_id: str) -> Proposal:
        """Load a principal-scoped proposal, marking it ``EXPIRED`` if past TTL."""
        now = self._clock.now()
        with session_scope(self._engine) as session:
            scoped = ScopedSession(session, principal)
            row, snapshot, runtimes = self._load_proposal(scoped, proposal_id, now=now)
            return self._to_view(row, snapshot, runtimes)

    def transition(
        self,
        principal: Principal,
        proposal_id: str,
        *,
        expected: ProposalState | str,
        to: ProposalState | str,
        reason: str | None = None,
    ) -> Proposal:
        """Atomically compare-and-swap proposal state; raises on invalid/concurrent transitions."""
        del reason
        expected_state = _normalize_state(expected)
        target_state = _normalize_state(to)
        if target_state not in ALLOWED_TRANSITIONS[expected_state]:
            raise InvalidTransitionError()

        now = self._clock.now()
        with session_scope(self._engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            scoped = ScopedSession(session, principal)
            row, _, _ = self._load_proposal(scoped, proposal_id, now=now)
            if row.state == ProposalState.EXPIRED.value and target_state != ProposalState.EXPIRED:
                raise ProposalExpiredError()
            if row.state != expected_state.value:
                raise InvalidTransitionError()
            result = session.execute(
                update(ProposalRecord)
                .where(
                    ProposalRecord.proposal_id == proposal_id,
                    ProposalRecord.principal_key == principal.key,
                    ProposalRecord.state == expected_state.value,
                )
                .values(state=target_state.value)
            )
            if result.rowcount != 1:  # type: ignore[attr-defined]
                raise InvalidTransitionError()
            session.expire(row)
            row, snapshot, runtimes = self._load_proposal(scoped, proposal_id, now=now)
            return self._to_view(row, snapshot, runtimes)

    def _revoke_active_approvals(
        self, session: Session, principal: Principal, proposal_id: str, now: datetime
    ) -> None:
        session.execute(
            update(ApprovalRecord)
            .where(
                ApprovalRecord.proposal_id == proposal_id,
                ApprovalRecord.principal_key == principal.key,
                ApprovalRecord.consumed_at.is_(None),
                ApprovalRecord.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

    def issue_approval(
        self,
        principal: Principal,
        proposal_id: str,
        *,
        request_id: str | None = None,
    ) -> ApprovalHandle:
        """Issue a single-use, 5-minute approval handle stored only as a SHA-256 hash."""
        now = self._clock.now()
        expires_at = now + timedelta(seconds=self._ttl_seconds)
        raw_handle = secrets.token_urlsafe(32)
        handle_hash = _hash_handle(raw_handle)
        with session_scope(self._engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            scoped = ScopedSession(session, principal)
            row, snapshot, _ = self._load_proposal(scoped, proposal_id, now=now)
            if row.state == ProposalState.EXPIRED.value:
                raise ProposalExpiredError()
            if row.state != ProposalState.PROPOSED.value:
                raise InvalidTransitionError()
            if digest(principal.key, snapshot) != row.digest:
                raise ApprovalInvalidError()
            self._revoke_active_approvals(session, principal, proposal_id, now)
            scoped.add(
                ApprovalRecord(
                    approval_id=f"appr_{uuid4().hex[:16]}",
                    proposal_id=proposal_id,
                    principal_key=principal.key,
                    account_ref=row.account_ref,
                    channel_id=row.target_channel,
                    digest=row.digest,
                    handle_hash=handle_hash,
                    request_id=request_id,
                    expires_at=min(expires_at, _as_utc(row.expires_at)),
                    created_at=now,
                )
            )
            scoped.flush()
        return ApprovalHandle(
            handle=raw_handle, expires_at=min(expires_at, _as_utc(row.expires_at))
        )

    def consume_approval(
        self,
        principal: Principal,
        proposal_id: str,
        handle: str,
        *,
        request_id: str | None = None,
        current_google_sub: str | None = None,
        current_channel_id: str | None = None,
    ) -> ApprovedSnapshot:
        """Atomically verify and consume *handle*, transitioning ``PROPOSED -> APPROVED``."""
        if not handle:
            raise ApprovalInvalidError()
        now = self._clock.now()
        presented_hash = _hash_handle(handle)
        with session_scope(self._engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            scoped = ScopedSession(session, principal)
            row, snapshot, _ = self._load_proposal(scoped, proposal_id, now=now)
            if row.state == ProposalState.EXPIRED.value:
                raise ProposalExpiredError()
            if row.state != ProposalState.PROPOSED.value:
                raise ApprovalInvalidError()
            if digest(principal.key, snapshot) != row.digest:
                raise ApprovalInvalidError()
            if current_google_sub is not None and current_google_sub != row.account_ref:
                raise ApprovalInvalidError()
            if current_channel_id is not None and current_channel_id != row.target_channel:
                raise ApprovalInvalidError()

            candidates = list(
                scoped.scalars(
                    scoped.select(ApprovalRecord).where(
                        ApprovalRecord.proposal_id == proposal_id,
                        ApprovalRecord.consumed_at.is_(None),
                        ApprovalRecord.revoked_at.is_(None),
                    )
                )
            )
            matched: ApprovalRecord | None = None
            for cand in candidates:
                if constant_time_equals(cand.handle_hash, presented_hash):
                    matched = cand
                    break
            if matched is None:
                raise ApprovalInvalidError()
            if _as_utc(matched.expires_at) <= now:
                raise ProposalExpiredError()
            if (
                request_id is not None
                and matched.request_id is not None
                and matched.request_id == request_id
            ):
                raise ApprovalInvalidError()
            if matched.digest != row.digest or matched.account_ref != row.account_ref:
                raise ApprovalInvalidError()
            if matched.channel_id != row.target_channel:
                raise ApprovalInvalidError()

            upd_appr = session.execute(
                update(ApprovalRecord)
                .where(
                    ApprovalRecord.approval_id == matched.approval_id,
                    ApprovalRecord.principal_key == principal.key,
                    ApprovalRecord.consumed_at.is_(None),
                    ApprovalRecord.revoked_at.is_(None),
                )
                .values(consumed_at=now)
            )
            upd_prop = session.execute(
                update(ProposalRecord)
                .where(
                    ProposalRecord.proposal_id == proposal_id,
                    ProposalRecord.principal_key == principal.key,
                    ProposalRecord.state == ProposalState.PROPOSED.value,
                )
                .values(state=ProposalState.APPROVED.value)
            )
            if upd_appr.rowcount != 1 or upd_prop.rowcount != 1:  # type: ignore[attr-defined]
                raise ApprovalInvalidError()
            return ApprovedSnapshot(
                proposal_id=proposal_id,
                principal=principal,
                google_sub=snapshot.google_sub,
                channel_id=snapshot.channel_id,
                title=snapshot.title,
                description=snapshot.description,
                privacy=snapshot.privacy,
                video_ids=snapshot.video_ids,
                digest=row.digest,
            )

    def edit(
        self,
        principal: Principal,
        proposal_id: str,
        changes: dict[str, Any],
        *,
        owned_channel_id: str | None = None,
    ) -> Proposal:
        """Invalidate outstanding approvals and supersede *proposal_id* with a new draft."""
        now = self._clock.now()
        # Any edit request invalidates outstanding handles even if the edit is rejected.
        with session_scope(self._engine) as revoke_session:
            revoke_session.execute(text("BEGIN IMMEDIATE"))
            self._revoke_active_approvals(revoke_session, principal, proposal_id, now)

        with session_scope(self._engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            scoped = ScopedSession(session, principal)
            row, snapshot, runtimes = self._load_proposal(scoped, proposal_id, now=now)

            if row.state == ProposalState.EXPIRED.value:
                raise ProposalExpiredError()
            if row.state not in {ProposalState.PROPOSED.value, ProposalState.APPROVED.value}:
                raise InvalidTransitionError()

            new_channel = changes.get("channel_id", snapshot.channel_id)
            if owned_channel_id is not None and new_channel != owned_channel_id:
                raise ApprovalInvalidError()

            new_snapshot = replace(
                snapshot,
                title=changes.get("title", snapshot.title),
                description=changes.get("description", snapshot.description),
                privacy=changes.get("privacy", snapshot.privacy),
                video_ids=tuple(changes.get("video_ids", snapshot.video_ids)),
                constraints=changes.get("constraints", snapshot.constraints),
                channel_id=new_channel,
            )
            session.execute(
                update(ProposalRecord)
                .where(
                    ProposalRecord.proposal_id == proposal_id,
                    ProposalRecord.principal_key == principal.key,
                )
                .values(state=ProposalState.SUPERSEDED.value)
            )

        runtime_by_video = dict(zip(snapshot.video_ids, runtimes, strict=True))
        return self.create_draft(
            principal,
            new_snapshot,
            runtimes=tuple(runtime_by_video.get(video_id) for video_id in new_snapshot.video_ids),
        )

    def expire_due(self, now: datetime | None = None) -> int:
        """Atomically expire all ``PROPOSED``/``APPROVED`` proposals past TTL and kill handles."""
        cutoff = _as_utc(now if now is not None else self._clock.now())
        expirable = (ProposalState.PROPOSED.value, ProposalState.APPROVED.value)
        with session_scope(self._engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            due_ids = list(
                session.scalars(
                    select(ProposalRecord.proposal_id).where(
                        ProposalRecord.state.in_(expirable),
                        ProposalRecord.expires_at <= cutoff,
                    )
                )
            )
            if not due_ids:
                return 0
            session.execute(
                update(ApprovalRecord)
                .where(
                    ApprovalRecord.proposal_id.in_(due_ids),
                    ApprovalRecord.consumed_at.is_(None),
                    ApprovalRecord.revoked_at.is_(None),
                )
                .values(revoked_at=cutoff)
            )
            result = session.execute(
                update(ProposalRecord)
                .where(
                    ProposalRecord.proposal_id.in_(due_ids),
                    ProposalRecord.state.in_(expirable),
                )
                .values(state=ProposalState.EXPIRED.value)
            )
            return int(result.rowcount or 0)  # type: ignore[attr-defined]

    def purge_terminal(self, older_than: timedelta | None = None) -> int:
        """Delete terminal proposals (and cascaded items/approvals)."""
        cutoff = self._clock.now() - (older_than or timedelta(0))
        terminal_values = [s.value for s in TERMINAL_STATES]
        with session_scope(self._engine) as session:
            result = session.execute(
                delete(ProposalRecord).where(
                    ProposalRecord.state.in_(terminal_values),
                    ProposalRecord.created_at <= cutoff,
                )
            )
            return int(result.rowcount or 0)  # type: ignore[attr-defined]

    def purge_principal(self, principal: Principal) -> int:
        """Delete all proposals and approvals belonging to *principal*."""
        with session_scope(self._engine) as session:
            result = session.execute(
                delete(ProposalRecord).where(ProposalRecord.principal_key == principal.key)
            )
            return int(result.rowcount or 0)  # type: ignore[attr-defined]
