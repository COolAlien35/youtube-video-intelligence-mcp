"""FR-3 account-based video recommendations using connected liked videos."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel

from yt_intel.common import AppError, ErrorCode
from yt_intel.common.untrusted import sanitize_untrusted
from yt_intel.provider.models import AccountRef
from yt_intel.quota import (
    PrincipalLimiter,
    QuotaPlan,
    QuotaPlanner,
    batched_lookup_units,
    cost_of,
)
from yt_intel.services.candidates import POOL, gather_video_candidates
from yt_intel.services.channel_ranking import Document, RankedItem, VideoRankingEngine
from yt_intel.services.engagement import Coverage
from yt_intel.services.engagement_fixture import require_connected_account
from yt_intel.services.profile import build_interest_profile

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from yt_intel.common import Principal
    from yt_intel.config import Settings
    from yt_intel.provider.base import YouTubeProvider
    from yt_intel.server.oauth_routes import GoogleLink

DEFAULT_LIMIT = 10
MAX_LIMIT = 25
_LIKE_CAP = 1000


class RecommendedVideo(BaseModel):
    video_id: str
    title: str
    canonical_link: str
    channel_title: str | None
    duration_seconds: int | None
    score: float
    explanation: str


class RecommendationsResult(BaseModel):
    items: list[RecommendedVideo]
    insufficient_data: bool = False
    insufficient_data_reason: str | None = None
    signals_used: dict[str, int]
    duplicates_collapsed: dict[str, int]
    coverage: dict[str, Coverage]
    pool_limit: int = POOL
    cap_disclosure: str
    qualifiers: list[str]
    source: str = "YouTube (synthetic fixture data)"
    provenance: str = (
        "Based only on videos you liked and channels you subscribe to; "
        "not watch history. Metadata overlap only."
    )


def _explain(item: RankedItem, *, subscribed: bool) -> str:
    if not item.score:
        base = "No matching metadata signals in this candidate pool."
    else:
        terms = [term for term in item.top_terms if term.isalnum() and len(term) <= 24][:3]
        fields = ", ".join(
            f"{field} {value / item.score:.0%}"
            for field, value in item.factors.items()
            if field in {"title", "description", "keywords", "category", "tags"} and value > 0
        )
        base = f"Score contributions: {fields}."
        if terms:
            base += " Shared terms: " + ", ".join(terms) + "."
    if subscribed:
        base += " From a channel you subscribe to."
    return base[:240]


class RecommendationService:
    """Recommend non-liked videos using connected account signals and metadata ranking."""

    def __init__(
        self,
        engine: Engine,
        link: GoogleLink | None,
        provider: YouTubeProvider,
        planner: QuotaPlanner,
        limiter: PrincipalLimiter,
        settings: Settings,
        ranking: VideoRankingEngine | None = None,
    ) -> None:
        self._engine = engine
        self._link = link
        self._provider = provider
        self._planner = planner
        self._limiter = limiter
        self._settings = settings
        self._ranking = ranking or VideoRankingEngine()

    async def run(
        self, principal: Principal, *, max_results: int = DEFAULT_LIMIT
    ) -> RecommendationsResult:
        if not 1 <= max_results <= MAX_LIMIT:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"max_results must be between 1 and {MAX_LIMIT}",
                details={"max_results": max_results},
            )
        account = await require_connected_account(self._engine, self._link, principal)
        cap = _LIKE_CAP
        search_cost = cost_of("search.list")
        reserved_plan = QuotaPlan(
            common_units=batched_lookup_units(cap)
            + search_cost.common_units
            + batched_lookup_units(POOL),
            search_calls=search_cost.search_calls,
        )
        with ExitStack() as stack:
            stack.enter_context(self._limiter.acquire_workflow(principal))
            reservation = self._planner.reserve(principal, reserved_plan)
            actual_common = 0
            actual_search = 0
            try:
                liked_videos = await self._provider.list_liked_videos(
                    AccountRef(account), limit=cap
                )
                actual_common += max(1, batched_lookup_units(min(cap, len(liked_videos))))
                limited = len(liked_videos) >= cap
                liked_coverage = Coverage(
                    source="liked_videos",
                    unit="liked_videos",
                    time_basis="video_published_at",
                    fetched_count=min(cap, len(liked_videos)),
                    reported_total=None,
                    cap=cap,
                    truncated=limited,
                    truncation_reason="Capped at 1,000 liked videos." if limited else None,
                    fetched_at=datetime.now(UTC),
                    from_cache=False,
                )

                profile = build_interest_profile(liked_videos)
                cap_disclosure = "YouTube exposes at most the 1,000 most recent liked videos; " + (
                    "this account reached the 1,000-like cap."
                    if limited
                    else "this account was within the 1,000-like cap."
                )
                qualifiers = [
                    "Playlist contents are not used.",
                    f"Candidate pool is bounded to {POOL} search results.",
                ]
                if limited:
                    qualifiers.append("Liked-video signal loading was truncated at 1,000 items.")

                if not profile.usable:
                    return RecommendationsResult(
                        items=[],
                        insufficient_data=True,
                        insufficient_data_reason="no_usable_signals",
                        signals_used=profile.signals_used,
                        duplicates_collapsed=profile.duplicates_collapsed,
                        coverage={"liked_videos": liked_coverage},
                        cap_disclosure=cap_disclosure,
                        qualifiers=qualifiers,
                    )

                gathered = await gather_video_candidates(
                    self._provider,
                    profile.query,
                    exclude_ids=profile.liked_ids,
                    pool_limit=POOL,
                    fallback_query="discovery",
                )
                actual_common += gathered.common_units
                actual_search += gathered.search_calls
            finally:
                reservation.commit(
                    QuotaPlan(common_units=actual_common, search_calls=actual_search)
                )

        if not gathered.videos:
            return RecommendationsResult(
                items=[],
                insufficient_data=True,
                insufficient_data_reason="no_candidates_found",
                signals_used=profile.signals_used,
                duplicates_collapsed=profile.duplicates_collapsed,
                coverage={"liked_videos": liked_coverage},
                cap_disclosure=cap_disclosure,
                qualifiers=qualifiers,
            )

        candidate_docs = [
            Document(
                video.id,
                video.title,
                video.description,
                video.tags or (),
                video.category_id,
            )
            for video in gathered.videos.values()
        ]
        weights = self._ranking.weights_for(profile.seed_document)
        ranked = self._ranking.rank(
            profile.seed_document,
            candidate_docs,
            weights=weights,
            top_k=max_results,
        )
        if not ranked:
            ranked = [
                RankedItem(id=vid, score=0.0, factors={}, top_terms=())
                for vid in sorted(gathered.videos)[:max_results]
            ]
        items = [
            RecommendedVideo(
                video_id=item.id,
                title=sanitize_untrusted(gathered.videos[item.id].title, max_len=120),
                canonical_link=f"https://www.youtube.com/watch?v={item.id}",
                channel_title=(
                    sanitize_untrusted(gathered.videos[item.id].channel_title or "", max_len=80)
                    or None
                ),
                duration_seconds=gathered.videos[item.id].duration_seconds,
                score=item.score,
                explanation=_explain(
                    item,
                    subscribed=gathered.videos[item.id].channel_id
                    in profile.subscribed_channel_ids,
                ),
            )
            for item in ranked
            if item.id in gathered.videos
        ]
        return RecommendationsResult(
            items=items,
            insufficient_data=False,
            signals_used=profile.signals_used,
            duplicates_collapsed=profile.duplicates_collapsed,
            coverage={"liked_videos": liked_coverage},
            cap_disclosure=cap_disclosure,
            qualifiers=qualifiers,
        )
