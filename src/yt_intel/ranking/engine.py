"""Deterministic field-weighted TF-IDF/cosine ranking over an in-memory pool."""

import math
import re
import unicodedata
from collections import Counter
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


def tokenize(text: str) -> tuple[str, ...]:
    """Normalize compatibility forms and split on Unicode non-alphanumerics."""
    normalized = unicodedata.normalize("NFKC", text).lower()
    return tuple(re.findall(r"[^\W_]+", normalized))


def applied_weights(seed: Document, weights: WeightProfile) -> dict[str, float]:
    available = {
        "title": bool(tokenize(seed.title)),
        "description": bool(tokenize(seed.description)),
        "tags": bool(tokenize(" ".join(seed.tags or ()))),
        "category": bool(seed.category),
    }
    active = {
        field: getattr(weights, field) if present else 0.0 for field, present in available.items()
    }
    total = math.fsum(active.values())
    return {field: value / total if total else 0.0 for field, value in active.items()}


def _vectors(texts: list[str]) -> list[dict[str, float]]:
    counts = [Counter(tokenize(text)) for text in texts]
    frequencies = Counter(term for count in counts for term in count)
    vectors = []
    for count in counts:
        vector = {
            term: count[term] * (math.log((1 + len(texts)) / (1 + frequencies[term])) + 1)
            for term in sorted(count)
        }
        length = math.sqrt(math.fsum(value * value for value in vector.values()))
        vectors.append({term: value / length for term, value in vector.items()} if length else {})
    return vectors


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
        """Score unique candidates, keeping the first record for each canonical ID."""
        if top_k < 0:
            raise ValueError("top_k must be non-negative")
        unique: dict[str, Document] = {}
        for document in candidates:
            if document.id != seed.id:
                unique.setdefault(document.id, document)
        pool = [unique[key] for key in sorted(unique)]
        if not pool or top_k == 0:
            return []
        documents = [seed, *pool]
        actual = applied_weights(seed, weights)
        factors = [{f"w_{field}": value for field, value in actual.items()} for _ in pool]
        terms: list[Counter[str]] = [Counter() for _ in pool]
        for field, texts in (
            ("title", [d.title for d in documents]),
            ("description", [d.description for d in documents]),
            ("tags", [" ".join(d.tags or ()) for d in documents]),
        ):
            first, *others = _vectors(texts)
            for index, vector in enumerate(others):
                overlap = {
                    term: first[term] * vector[term]
                    for term in sorted(first.keys() & vector.keys())
                }
                cosine = math.fsum(overlap.values())
                factors[index][f"cos_{field}"] = cosine
                factors[index][field] = actual[field] * cosine
                terms[index].update(
                    {
                        term: actual[field] * value
                        for term, value in overlap.items()
                        if actual[field] * value > 0
                    }
                )
        result = []
        for index, document in enumerate(pool):
            category = float(bool(seed.category) and seed.category == document.category)
            factors[index]["cos_category"] = category
            factors[index]["category"] = actual["category"] * category
            score = round(math.fsum(factors[index][field] for field in actual), 12)
            top_terms = tuple(
                sorted(terms[index], key=lambda term: (-terms[index][term], term))[:5]
            )
            result.append(RankedItem(document.id, score, factors[index], top_terms))
        return sorted(result, key=lambda item: (-item.score, item.id))[:top_k]
