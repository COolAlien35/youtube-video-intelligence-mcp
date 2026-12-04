"""FR-5 playlist proposal, MRTR confirmation, and operation status services."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime  # noqa: TC003
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from yt_intel.common import AppError, ErrorCode
from yt_intel.common.errors import (
    ApprovalInvalidError,
    ConstraintViolationError,
    ReauthorizationRequiredError,
    WriteScopeRequiredError,
)
from yt_intel.common.untrusted import sanitize_untrusted
from yt_intel.operations.models import (
    ApprovedSnapshotCopy,
    OperationStatus,
    estimate_write_units,
)
from yt_intel.playlists.constraints import (
    PlaylistCandidate,
    PlaylistConstraints,
    filter_candidates,
)
from yt_intel.proposals import ProposalRepo, ProposalSnapshot, ProposalState
from yt_intel.provider.write import YOUTUBE_WRITE_SCOPE
from yt_intel.quota import (
    PrincipalLimiter,
    QuotaPlan,
    QuotaPlanner,
    batched_lookup_units,
    cost_of,
)
from yt_intel.services.candidates import POOL, gather_video_candidates
from yt_intel.services.channel_ranking import Document, VideoRankingEngine
from yt_intel.services.video_seed import resolve_seed

if TYPE_CHECKING:
    from yt_intel.common import Principal
    from yt_intel.config import Settings
    from yt_intel.operations import OperationRepo, PlaylistExecutor, Reconciler
    from yt_intel.operations.executor import AccessTokenSource
    from yt_intel.provider.base import YouTubeProvider
    from yt_intel.provider.write import PlaylistWriteProvider

_MAX_TITLE_LEN = 150
_MAX_DESCRIPTION_LEN = 5000


class ProposalRequest(BaseModel):
    topic: str
    max_total_seconds: int
    max_video_seconds: int | None = None
    language: str | None = None
    visibility: str = "private"
    seed: str | None = None
    max_items: int = 10


class ProposedVideo(BaseModel):
    video_id: str
    title: str
    channel_title: str | None
    canonical_link: str
    duration_seconds: int | None


class ProposalPreview(BaseModel):
    proposal_id: str
    state: str
    title: str
    description: str
    channel_id: str
    visibility: str
    videos: list[ProposedVideo]
    item_count: int
    total_runtime_seconds: int
    constraints: dict[str, Any]
    excluded_counts: dict[str, int]
    excluded_sample: list[dict[str, str]]
    warnings: list[str]
    estimated_write_units: int
    expires_at: datetime
    writes_made: bool = False
    notice: str = "Preview only. Zero writes have been performed."


class ConfirmRoundOne(BaseModel):
    status: Literal["input_required"] = "input_required"
    proposal_id: str
    approval_handle: str
    title: str
    item_count: int
    total_runtime_seconds: int
    visibility: str
    channel_id: str
    estimated_write_units: int
    expires_at: datetime
    options: tuple[str, str] = ("approve", "reject")
    writes_made: bool = False


class ConfirmRejected(BaseModel):
    proposal_id: str
    state: str
    writes_made: bool = False


class OperationItemOut(BaseModel):
    position: int
    video_id: str
    outcome: str
    external_item_id: str | None
    error_code: str | None
    attempts: int


class OperationStatusOut(BaseModel):
    operation_id: str
    proposal_id: str
    state: str
    channel_id: str
    external_playlist_id: str | None
    planned_units: int
    committed_units: int
    resume_count: int
    items: list[OperationItemOut]


def operation_status_to_out(status: OperationStatus) -> OperationStatusOut:
    """Convert internal :class:`OperationStatus` dataclass to Pydantic output."""
    return OperationStatusOut(
        operation_id=status.operation_id,
        proposal_id=status.proposal_id,
        state=status.state.value,
        channel_id=status.channel_id,
        external_playlist_id=status.target_playlist_id,
        planned_units=status.planned_units,
        committed_units=status.committed_units,
        resume_count=status.resume_count,
        items=[
            OperationItemOut(
                position=item.position,
                video_id=item.video_id,
                outcome=item.outcome.value,
                external_item_id=item.external_item_id,
                error_code=item.error_code,
                attempts=item.attempts,
            )
            for item in status.items
        ],
    )


class PlaylistProposalService:
    """Create immutable, constraint-validated playlist proposals with zero writes."""

    def __init__(
        self,
        *,
        settings: Settings,
        read_provider: YouTubeProvider,
        write_provider: PlaylistWriteProvider,
        token_source: AccessTokenSource,
        planner: QuotaPlanner,
        limiter: PrincipalLimiter,
        repo: ProposalRepo,
        ranking: VideoRankingEngine | None = None,
    ) -> None:
        self._settings = settings
        self._read = read_provider
        self._write = write_provider
        self._tokens = token_source
        self._planner = planner
        self._limiter = limiter
        self._repo = repo
        self._ranking = ranking or VideoRankingEngine()

    def _require_write_scope(self, principal: Principal) -> str:
        # Verify base account connectivity first, then incremental write scope.
        self._tokens.access_token(principal, required_scopes=())
        try:
            self._tokens.access_token(principal, required_scopes=(YOUTUBE_WRITE_SCOPE,))
        except ReauthorizationRequiredError as exc:
            raise WriteScopeRequiredError() from exc
        return principal.subject

    async def propose(self, principal: Principal, request: ProposalRequest) -> ProposalPreview:
        """Validate scope, channel, constraints, and rank candidates with zero writes."""
        topic = sanitize_untrusted(request.topic, max_len=_MAX_TITLE_LEN).strip()
        if not topic:
            raise ConstraintViolationError()
        constraints = PlaylistConstraints(
            topic=topic,
            max_total_seconds=request.max_total_seconds,
            max_video_seconds=request.max_video_seconds,
            language=request.language,
            max_items=min(request.max_items, self._settings.max_playlist_items),
            privacy=request.visibility or "private",
        )

        with ExitStack() as stack:
            stack.enter_context(self._limiter.acquire_workflow(principal))
            self._require_write_scope(principal)
            channel = await self._write.get_my_channel(principal)

            search = cost_of("search.list")
            reserved = QuotaPlan(
                common_units=(1 if request.seed else 0)
                + search.common_units
                + batched_lookup_units(POOL),
                search_calls=search.search_calls,
            )
            reservation = self._planner.reserve(principal, reserved)
            common_spent = 0
            searches_spent = 0
            try:
                seed_doc: Document
                if request.seed:
                    common_spent += 1
                    seed_video = await resolve_seed(self._read, request.seed)
                    seed_doc = Document(
                        seed_video.id,
                        seed_video.title,
                        seed_video.description,
                        seed_video.tags or (),
                        seed_video.category_id,
                    )
                    query = seed_video.title
                    exclude_ids: tuple[str, ...] = (seed_video.id,)
                else:
                    seed_doc = Document("topic-seed", topic, topic, (topic,), None)
                    query = topic
                    exclude_ids = ()

                def _record_spend(c: int, s: int) -> None:
                    nonlocal common_spent, searches_spent
                    common_spent += c
                    searches_spent += s

                gathered = await gather_video_candidates(
                    self._read,
                    query,
                    exclude_ids=exclude_ids,
                    pool_limit=POOL,
                    fallback_query="discovery",
                    on_spend=_record_spend,
                )
            finally:
                reservation.commit(
                    QuotaPlan(common_units=common_spent, search_calls=searches_spent)
                )

        candidate_docs = [
            Document(v.id, v.title, v.description, v.tags or (), v.category_id)
            for v in gathered.videos.values()
        ]
        weights = self._ranking.weights_for(seed_doc)
        ranked = self._ranking.rank(seed_doc, candidate_docs, weights=weights, top_k=POOL)
        score_by_id = {item.id: item.score for item in ranked}

        candidates = [
            PlaylistCandidate(
                video_id=video.id,
                title=sanitize_untrusted(video.title, max_len=120),
                channel_title=sanitize_untrusted(video.channel_title or "", max_len=80),
                duration_seconds=video.duration_seconds,
                language=video.default_audio_language,
                relevance=score_by_id.get(video.id, 0.0),
            )
            for video in gathered.videos.values()
        ]
        filtered = filter_candidates(
            candidates,
            constraints,
            max_playlist_items=self._settings.max_playlist_items,
        )
        if not filtered.selected:
            raise ConstraintViolationError()

        title = sanitize_untrusted(f"{topic} Playlist", max_len=_MAX_TITLE_LEN)
        description = sanitize_untrusted(
            f"Curated playlist for {topic}.", max_len=_MAX_DESCRIPTION_LEN
        )
        video_ids = tuple(item.video_id for item in filtered.selected)
        runtimes = tuple(item.duration_seconds for item in filtered.selected)
        total_runtime = sum(item.duration_seconds or 0 for item in filtered.selected)
        est_units = estimate_write_units(len(video_ids))

        warnings = list(filtered.warnings)
        warnings.append(f"Estimated YouTube write cost: {est_units} quota units.")
        if constraints.privacy == "private":
            warnings.append("Playlist visibility defaults to private.")

        snapshot = ProposalSnapshot(
            title=title,
            description=description,
            privacy=constraints.privacy,
            video_ids=video_ids,
            constraints=constraints,
            channel_id=channel.channel_id,
            google_sub=principal.subject,
        )
        stored = self._repo.create_draft(principal, snapshot, warnings=warnings, runtimes=runtimes)

        excluded_counts: dict[str, int] = {}
        for _, reason in filtered.excluded:
            excluded_counts[reason] = excluded_counts.get(reason, 0) + 1
        excluded_sample = [
            {"video_id": vid, "reason": reason} for vid, reason in filtered.excluded[:5]
        ]
        return ProposalPreview(
            proposal_id=stored.proposal_id,
            state=stored.state.value,
            title=title,
            description=description,
            channel_id=channel.channel_id,
            visibility=constraints.privacy,
            videos=[
                ProposedVideo(
                    video_id=item.video_id,
                    title=item.title,
                    channel_title=item.channel_title or None,
                    canonical_link=f"https://www.youtube.com/watch?v={item.video_id}",
                    duration_seconds=item.duration_seconds,
                )
                for item in filtered.selected
            ],
            item_count=len(video_ids),
            total_runtime_seconds=total_runtime,
            constraints=asdict(constraints),
            excluded_counts=excluded_counts,
            excluded_sample=excluded_sample,
            warnings=warnings,
            estimated_write_units=est_units,
            expires_at=stored.expires_at,
        )


class PlaylistConfirmService:
    """Two-step MRTR confirmation and execution service."""

    def __init__(
        self,
        *,
        repo: ProposalRepo,
        executor: PlaylistExecutor,
        write_provider: PlaylistWriteProvider,
    ) -> None:
        self._repo = repo
        self._executor = executor
        self._write = write_provider

    def round_one(
        self,
        principal: Principal,
        proposal_id: str,
        *,
        request_id: str | None = None,
    ) -> ConfirmRoundOne:
        """Issue a single-use approval handle and return the confirmation prompt."""
        proposal = self._repo.get(principal, proposal_id)
        handle = self._repo.issue_approval(principal, proposal_id, request_id=request_id)
        return ConfirmRoundOne(
            proposal_id=proposal_id,
            approval_handle=handle.handle,
            title=proposal.snapshot.title,
            item_count=len(proposal.snapshot.video_ids),
            total_runtime_seconds=proposal.total_runtime_seconds,
            visibility=proposal.snapshot.privacy,
            channel_id=proposal.snapshot.channel_id,
            estimated_write_units=estimate_write_units(len(proposal.snapshot.video_ids)),
            expires_at=handle.expires_at,
        )

    async def round_two(
        self,
        principal: Principal,
        proposal_id: str,
        *,
        decision: Literal["approve", "reject"],
        handle: str | None = None,
        request_id: str | None = None,
    ) -> ConfirmRejected | OperationStatusOut:
        """Consume approval handle and execute, or reject the proposal."""
        if decision == "reject":
            updated = self._repo.transition(
                principal,
                proposal_id,
                expected=ProposalState.PROPOSED,
                to=ProposalState.REJECTED,
                reason="user_rejected",
            )
            return ConfirmRejected(proposal_id=proposal_id, state=updated.state.value)

        if not handle:
            raise ApprovalInvalidError()
        channel = await self._write.get_my_channel(principal)
        approved = self._repo.consume_approval(
            principal,
            proposal_id,
            handle,
            request_id=request_id,
            current_google_sub=principal.subject,
            current_channel_id=channel.channel_id,
        )
        copy = ApprovedSnapshotCopy(
            proposal_id=approved.proposal_id,
            principal=approved.principal,
            google_sub=approved.google_sub,
            channel_id=approved.channel_id,
            title=approved.title,
            description=approved.description,
            privacy=approved.privacy,
            video_ids=approved.video_ids,
            digest=approved.digest,
        )
        op_status = await self._executor.execute(principal, copy)
        return operation_status_to_out(op_status)


async def get_or_resume_operation(
    principal: Principal,
    operation_id: str,
    *,
    resume: bool,
    op_repo: OperationRepo,
    reconciler: Reconciler,
    executor: PlaylistExecutor,
) -> OperationStatusOut:
    """Read operation status, optionally reconciling and resuming non-terminal operations."""
    status = op_repo.get_status(principal, operation_id)
    if status is None:
        raise AppError(
            ErrorCode.NOT_FOUND_OR_UNAVAILABLE,
            "Operation not found",
            details={"operation_id": operation_id},
        )
    if resume:
        if status.state.value in {"PARTIALLY_COMPLETED", "OUTCOME_UNCERTAIN"}:
            await reconciler.reconcile(principal, operation_id)
        status = await executor.resume(principal, operation_id)
    return operation_status_to_out(status)
