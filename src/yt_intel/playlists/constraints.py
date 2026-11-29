"""Pure deterministic FR-5 selection. Metadata never authorizes a write."""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from yt_intel.common.errors import ConstraintViolationError
from yt_intel.common.ids import parse_video_id

_LANGUAGE = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*")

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
    if (
        type(max_playlist_items) is not int
        or not 1 <= max_playlist_items <= 20
        or type(constraints.max_items) is not int
        or not 1 <= constraints.max_items <= max_playlist_items
        or constraints.privacy not in {"private", "unlisted", "public"}
        or not isinstance(constraints.topic, str)
    ):
        raise ConstraintViolationError()
    for value in (constraints.max_total_seconds, constraints.max_video_seconds):
        if value is not None and (type(value) is not int or value <= 0):
            raise ConstraintViolationError()
    language = constraints.language
    if language is not None and (
        not isinstance(language, str)
        or not _LANGUAGE.fullmatch(language)
        or language.lower().split("-")[0] == "und"
    ):
        raise ConstraintViolationError()


def _duration(value: int | None) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _primary(value: str | None) -> str | None:
    if not value or not _LANGUAGE.fullmatch(value):
        return None
    primary = value.lower().split("-")[0]
    return None if primary == "und" else primary


def filter_candidates(
    candidates: Sequence[PlaylistCandidate],
    constraints: PlaylistConstraints,
    *,
    max_playlist_items: int = 10,
) -> FilterResult:
    # Validate before touching even a lazy/hostile candidate sequence.
    validate_constraints(constraints, max_playlist_items=max_playlist_items)
    normalized = []
    for candidate in candidates:
        if isinstance(candidate.relevance, bool) or not math.isfinite(candidate.relevance):
            raise ConstraintViolationError()
        normalized.append(replace(candidate, video_id=parse_video_id(candidate.video_id)))
    ordered = sorted(normalized, key=lambda item: (-item.relevance, item.video_id))
    selected: list[PlaylistCandidate] = []
    excluded: list[tuple[str, ExclusionReason]] = []
    seen: set[str] = set()
    total = 0
    partial = False
    for candidate in ordered:
        reason: ExclusionReason | None = None
        duration = _duration(candidate.duration_seconds)
        primary = _primary(candidate.language)
        if len(selected) >= constraints.max_items:
            reason = "item_limit_reached"
        elif candidate.video_id in seen:
            reason = "duplicate"
        elif (
            constraints.max_video_seconds is not None or constraints.max_total_seconds is not None
        ) and duration is None:
            reason = "duration_unknown"
        elif (
            constraints.max_video_seconds is not None
            and duration is not None
            and duration > constraints.max_video_seconds
        ):
            reason = "video_too_long"
        elif (
            constraints.max_total_seconds is not None
            and duration is not None
            and total + duration > constraints.max_total_seconds
        ):
            reason = "total_cap_reached"
        elif constraints.language is not None:
            if primary is None:
                reason = "language_unknown"
            elif primary != _primary(constraints.language):
                reason = "language_mismatch"
        seen.add(candidate.video_id)
        if reason is not None:
            excluded.append((candidate.video_id, reason))
            continue
        # Preserve unknowns in the result; only runtime aggregation substitutes zero.
        selected.append(candidate)
        total += duration if duration is not None else 0
        partial |= duration is None
    warnings = []
    if len(selected) < constraints.max_items:
        warnings.append("fewer_than_requested")
    if not selected:
        warnings.append("all_excluded")
    if partial:
        warnings.append("runtime_covers_known_durations_only")
    if constraints.language is not None:
        warnings.append("language_relies_on_default_audio_language")
    return FilterResult(tuple(selected), tuple(excluded), tuple(warnings), total, partial)
