"""Pure, I/O-free interest profile builder for FR-3 personalized recommendations."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from yt_intel.ranking.engine import tokenize
from yt_intel.services.channel_ranking import Document

if TYPE_CHECKING:
    from collections.abc import Sequence

    from yt_intel.provider.account_models import PlaylistSummary
    from yt_intel.provider.models import Subscription, VideoMetadata

_MAX_TITLE_TERMS = 20
_MAX_TAG_TERMS = 25
_MAX_DESC_TERMS = 40
_MAX_QUERY_TERMS = 6


@dataclass(frozen=True)
class InterestProfile:
    """Deterministic, token-only account interest profile."""

    usable: bool
    seed_document: Document
    query: str
    signals_used: dict[str, int]
    duplicates_collapsed: dict[str, int]
    unusable_ignored: dict[str, int]
    term_counts: dict[str, int]
    term_sources: dict[str, tuple[str, ...]]
    liked_ids: frozenset[str]
    subscribed_channel_ids: frozenset[str]


def _top_terms(counter: Counter[str], limit: int) -> list[str]:
    return [term for term, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


def build_interest_profile(
    liked_videos: Sequence[VideoMetadata],
    subscriptions: Sequence[Subscription] = (),
    playlists: Sequence[PlaylistSummary] = (),
) -> InterestProfile:
    """Build a deduplicated, token-only :class:`InterestProfile` with zero recency weighting."""
    seen_likes: dict[str, VideoMetadata] = {}
    like_dups = 0
    for video in liked_videos:
        if video.id in seen_likes:
            like_dups += 1
        else:
            seen_likes[video.id] = video

    seen_subs: dict[str, Subscription] = {}
    sub_dups = 0
    for sub in subscriptions:
        if sub.channel_id in seen_subs:
            sub_dups += 1
        else:
            seen_subs[sub.channel_id] = sub

    seen_playlists: dict[str, PlaylistSummary] = {}
    playlist_dups = 0
    for playlist in playlists:
        if playlist.playlist_id in seen_playlists:
            playlist_dups += 1
        else:
            seen_playlists[playlist.playlist_id] = playlist

    title_counter: Counter[str] = Counter()
    tag_counter: Counter[str] = Counter()
    desc_counter: Counter[str] = Counter()
    category_counter: Counter[str] = Counter()
    term_counts: Counter[str] = Counter()
    term_sources: dict[str, set[str]] = defaultdict(set)

    usable_likes = 0
    unusable_likes = 0
    for video in seen_likes.values():
        v_title = tokenize(video.title)
        v_tags = [tok for tag in (video.tags or ()) for tok in tokenize(tag)]
        if not v_title and not v_tags:
            unusable_likes += 1
            continue
        usable_likes += 1
        for tok in v_title:
            title_counter[tok] += 1
            term_counts[tok] += 1
            term_sources[tok].add("liked_videos")
        for tok in v_tags:
            tag_counter[tok] += 1
            term_counts[tok] += 1
            term_sources[tok].add("liked_videos")
        if video.category_id:
            category_counter[video.category_id] += 1

    usable_subs = 0
    unusable_subs = 0
    for sub in seen_subs.values():
        sub_title = getattr(sub, "channel_title", None) or ""
        s_tokens = tokenize(sub_title)
        if not s_tokens:
            unusable_subs += 1
            continue
        usable_subs += 1
        for tok in s_tokens:
            desc_counter[tok] += 1
            term_counts[tok] += 1
            term_sources[tok].add("subscriptions")

    usable_playlists = 0
    unusable_playlists = 0
    for playlist in seen_playlists.values():
        p_tokens = tokenize(playlist.title or "")
        if not p_tokens:
            unusable_playlists += 1
            continue
        usable_playlists += 1
        for tok in p_tokens:
            desc_counter[tok] += 1
            term_counts[tok] += 1
            term_sources[tok].add("playlists")

    top_title = _top_terms(title_counter, _MAX_TITLE_TERMS)
    top_tags = tuple(_top_terms(tag_counter, _MAX_TAG_TERMS))
    top_desc = _top_terms(desc_counter, _MAX_DESC_TERMS)
    top_category = (
        sorted(category_counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        if category_counter
        else None
    )

    usable = bool(top_title or top_tags or top_desc)
    query_terms = _top_terms(term_counts, _MAX_QUERY_TERMS)
    query = " ".join(query_terms)[:160].strip()

    seed_document = Document(
        id="account-seed",
        title=" ".join(top_title),
        description=" ".join(top_desc),
        tags=top_tags,
        category=top_category,
    )
    return InterestProfile(
        usable=usable,
        seed_document=seed_document,
        query=query,
        signals_used={
            "liked_videos": usable_likes,
            "subscriptions": usable_subs,
            "playlists": usable_playlists,
        },
        duplicates_collapsed={
            "liked_videos": like_dups,
            "subscriptions": sub_dups,
            "playlists": playlist_dups,
        },
        unusable_ignored={
            "liked_videos": unusable_likes,
            "subscriptions": unusable_subs,
            "playlists": unusable_playlists,
        },
        term_counts=dict(sorted(term_counts.items())),
        term_sources={k: tuple(sorted(v)) for k, v in sorted(term_sources.items())},
        liked_ids=frozenset(seen_likes),
        subscribed_channel_ids=frozenset(seen_subs),
    )
