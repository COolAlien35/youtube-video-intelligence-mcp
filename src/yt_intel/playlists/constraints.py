"""Person C's pure FR-5 constraint API. Initial scaffold fails closed."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

ExclusionReason = Literal[
    "duration_unknown",
    "language_unknown",
    "language_mismatch",
    "video_too_long",
    "duplicate",
    "total_cap_reached",
    "item_limit_reached",
]


@dataclass(frozen=True)
class PlaylistCandidate:
    video_id: str
    title: str
    channel_title: str
    duration_seconds: int | None
    language: str | None
    relevance: float


@dataclass(frozen=True)
class PlaylistConstraints:
    topic: str = ""
    max_total_seconds: int | None = None
    max_video_seconds: int | None = None
    language: str | None = None
    max_items: int = 10
    privacy: str = "private"


@dataclass(frozen=True)
class FilterResult:
    selected: tuple[PlaylistCandidate, ...]
    excluded: tuple[tuple[str, ExclusionReason], ...]
    warnings: tuple[str, ...]
    total_known_seconds: int
    known_durations_only: bool


def validate_constraints(
    constraints: PlaylistConstraints,
    *,
    max_playlist_items: int = 10,
) -> None:
    raise NotImplementedError("Constraint validation must land before proposals can be enabled")


def filter_candidates(
    candidates: Sequence[PlaylistCandidate],
    constraints: PlaylistConstraints,
    *,
    max_playlist_items: int = 10,
) -> FilterResult:
    raise NotImplementedError("Constraint filtering is not implemented; refuse selection")
