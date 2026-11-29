"""Shared bounded video candidate-gathering helper for FR-1 and FR-3."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from yt_intel.quota import batched_lookup_units, cost_of

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from yt_intel.provider.base import YouTubeProvider
    from yt_intel.provider.models import VideoMetadata

POOL = 50
_VIDEO_ID_RE = re.compile(r"[\w-]{11}", re.ASCII)


@dataclass(frozen=True)
class CandidatePool:
    """Bounded search results paired with hydrated metadata and quota units spent."""

    pool: tuple[str, ...]
    videos: dict[str, VideoMetadata]
    common_units: int
    search_calls: int


async def gather_video_candidates(
    provider: YouTubeProvider,
    query: str,
    *,
    exclude_ids: Collection[str] = (),
    pool_limit: int = POOL,
    fallback_query: str | None = None,
    on_spend: Callable[[int, int], None] | None = None,
) -> CandidatePool:
    """Run a bounded ``search_videos`` call and hydrate non-excluded candidate metadata."""
    search = cost_of("search.list")
    common_units = 0
    search_calls = 0
    pool: tuple[str, ...] = ()

    def _spend(common: int, searches: int) -> None:
        nonlocal common_units, search_calls
        common_units += common
        search_calls += searches
        if on_spend is not None:
            on_spend(common, searches)

    if query:
        _spend(search.common_units, search.search_calls)
        page = await provider.search_videos(query, max_results=pool_limit, page_token=None)
        pool = page.video_ids[:pool_limit]

    if not pool and fallback_query and query != fallback_query:
        _spend(search.common_units, search.search_calls)
        page = await provider.search_videos(fallback_query, max_results=pool_limit, page_token=None)
        pool = page.video_ids[:pool_limit]

    excluded = frozenset(exclude_ids)
    ids = list(dict.fromkeys(i for i in pool if i not in excluded and _VIDEO_ID_RE.fullmatch(i)))
    videos: dict[str, VideoMetadata] = {}
    if ids:
        _spend(batched_lookup_units(len(ids)), 0)
        batch = await provider.get_videos(ids)
        videos = {
            v.id: v for v in batch.videos if v.id in ids and v.id not in batch.unavailable_ids
        }
    return CandidatePool(
        pool=pool,
        videos=videos,
        common_units=common_units,
        search_calls=search_calls,
    )
