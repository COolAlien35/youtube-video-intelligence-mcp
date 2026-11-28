"""Stable ranking interface. The scoring implementation follows in the engine PR."""

import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    description: str
    tags: tuple[str, ...]
    category: str | None = None


@dataclass(frozen=True)
class WeightProfile:
    title: float
    description: float
    tags: float
    category: float

    def __post_init__(self) -> None:
        values = (self.title, self.description, self.tags, self.category)
        if any(not math.isfinite(v) or v < 0 for v in values) or not math.isclose(sum(values), 1):
            raise ValueError("Weights must be finite, non-negative and sum to one")


VIDEO_WEIGHTS = WeightProfile(0.50, 0.30, 0.15, 0.05)
CHANNEL_WEIGHTS = WeightProfile(0.40, 0.40, 0.20, 0.0)


@dataclass(frozen=True)
class RankedItem:
    id: str
    score: float
    factors: dict[str, float]
    top_terms: tuple[str, ...]


class RankingEngine:
    def rank(
        self,
        seed: Document,
        candidates: Sequence[Document],
        *,
        weights: WeightProfile,
        top_k: int = 10,
    ) -> list[RankedItem]:
        """Interface scaffold returning canonical order until scoring lands."""
        if top_k < 0:
            raise ValueError("top_k must be non-negative")
        ids = sorted({doc.id for doc in candidates if doc.id != seed.id})
        return [RankedItem(key, 0.0, {}, ()) for key in ids[:top_k]]
