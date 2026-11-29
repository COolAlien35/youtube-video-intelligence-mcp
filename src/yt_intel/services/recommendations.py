"""FR-3 account-based video recommendations using connected liked videos."""

from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel

from yt_intel.common.untrusted import sanitize_untrusted
from yt_intel.provider.models import AccountRef, VideoMetadata
from yt_intel.quota import (
    PrincipalLimiter,
    QuotaPlan,
    QuotaPlanner,
    batched_lookup_units,
    cost_of,
)
from yt_intel.ranking.engine import tokenize
from yt_intel.services.channel_ranking import Document, RankedItem, VideoRankingEngine
from yt_intel.services.engagement import Coverage
from yt_intel.services.engagement_fixture import require_connected_account

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from yt_intel.common import Principal
    from yt_intel.config import Settings
    from yt_intel.provider.base import YouTubeProvider
    from yt_intel.server.oauth_routes import GoogleLink

POOL = 50
DEFAULT_LIMIT = 10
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
    coverage: dict[str, Coverage]
    source: str = "YouTube (synthetic fixture data)"
    provenance: str = (
        "Based on liked videos from your connected account, not watch history. "
        "Signal loading is capped at 1,000 liked videos; metadata overlap only."
    )


def _explain(item: RankedItem) -> str:
    if not item.score:
        return "No matching metadata signals in this candidate pool."
    terms = [term for term in item.top_terms if term.isalnum() and len(term) <= 24][:3]
    fields = ", ".join(
        f"{field} {value / item.score:.0%}"
        for field, value in item.factors.items()
        if field in {"title", "description", "keywords", "category", "tags"} and value > 0
    )
    message = f"Score contributions: {fields}."
    return (message + (" Shared terms: " + ", ".join(terms) + "." if terms else ""))[:240]


def _seed_document(videos: list[VideoMetadata]) -> tuple[Document, str] | None:
    title_tokens: list[str] = []
    desc_tokens: list[str] = []
    tag_tokens: list[str] = []
    categories: Counter[str] = Counter()

    for video in videos:
        title_tokens.extend(tokenize(video.title))
        desc_tokens.extend(tokenize(video.description))
        for tag in video.tags or ():
            tag_tokens.extend(tokenize(tag))
        if video.category_id:
            categories[video.category_id] += 1

    all_tokens = [*title_tokens, *tag_tokens, *desc_tokens]
    if not all_tokens:
        return None

    top_terms = [term for term, _ in Counter([*title_tokens, *tag_tokens]).most_common(6)]
    if not top_terms:
        top_terms = [term for term, _ in Counter(all_tokens).most_common(6)]
    query = " ".join(top_terms)[:160].strip()
    top_category = categories.most_common(1)[0][0] if categories else None
    doc = Document(
        id="account-seed",
        title=" ".join(title_tokens[:120]),
        description=" ".join(desc_tokens[:240]),
        tags=tuple(tag_tokens[:60]),
        category=top_category,
    )
    return doc, query


class RecommendationService:
    """Recommend non-liked videos using connected account likes and metadata ranking."""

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
        self, principal: Principal, *, limit: int = DEFAULT_LIMIT
    ) -> RecommendationsResult:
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

                seed = _seed_document(liked_videos)
                if seed is None:
                    return RecommendationsResult(
                        items=[],
                        insufficient_data=True,
                        coverage={"liked_videos": liked_coverage},
                    )
                seed_doc, query = seed

                page = await self._provider.search_videos(query, max_results=POOL)
                actual_common += search_cost.common_units
                actual_search += search_cost.search_calls
                candidate_ids = list(dict.fromkeys(page.video_ids))
                if not candidate_ids and query != "discovery":
                    page = await self._provider.search_videos("discovery", max_results=POOL)
                    actual_common += search_cost.common_units
                    actual_search += search_cost.search_calls
                    candidate_ids = list(dict.fromkeys(page.video_ids))

                liked_ids = {video.id for video in liked_videos}
                filtered_ids = [vid for vid in candidate_ids if vid not in liked_ids][:POOL]
                if not filtered_ids:
                    return RecommendationsResult(
                        items=[],
                        insufficient_data=True,
                        coverage={"liked_videos": liked_coverage},
                    )

                batch = await self._provider.get_videos(filtered_ids)
                actual_common += batched_lookup_units(len(filtered_ids))
            finally:
                reservation.commit(
                    QuotaPlan(common_units=actual_common, search_calls=actual_search)
                )

        by_id = {video.id: video for video in batch.videos if video.id not in liked_ids}
        candidate_docs = [
            Document(
                video.id,
                video.title,
                video.description,
                video.tags or (),
                video.category_id,
            )
            for video in by_id.values()
        ]
        weights = self._ranking.weights_for(seed_doc)
        ranked = self._ranking.rank(
            seed_doc,
            candidate_docs,
            weights=weights,
            top_k=max(1, min(limit, POOL)),
        )
        if not ranked and by_id:
            ranked = [
                RankedItem(id=vid, score=0.0, factors={}, top_terms=())
                for vid in sorted(by_id)[: max(1, min(limit, POOL))]
            ]
        items = [
            RecommendedVideo(
                video_id=item.id,
                title=sanitize_untrusted(by_id[item.id].title, max_len=120),
                canonical_link=f"https://www.youtube.com/watch?v={item.id}",
                channel_title=(
                    sanitize_untrusted(by_id[item.id].channel_title or "", max_len=80) or None
                ),
                duration_seconds=by_id[item.id].duration_seconds,
                score=item.score,
                explanation=_explain(item),
            )
            for item in ranked
            if item.id in by_id
        ]
        return RecommendationsResult(
            items=items,
            insufficient_data=False,
            coverage={"liked_videos": liked_coverage},
        )
