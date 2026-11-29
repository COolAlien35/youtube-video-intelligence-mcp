"""MCP tool handler for FR-3 account-based video recommendations."""

from typing import Any

from pydantic import BaseModel

from yt_intel.common import AppError, get_request_id
from yt_intel.server.auth import application_state
from yt_intel.services.recommendations import (
    DEFAULT_LIMIT,
    RecommendationService,
    RecommendationsResult,
)

from .envelope import BoundPrincipal


class RecommendationsEnvelope(BaseModel):
    ok: bool
    data: RecommendationsResult | None
    error: dict[str, Any] | None
    request_id: str


async def recommendations(
    max_results: int = DEFAULT_LIMIT, *, principal: BoundPrincipal
) -> RecommendationsEnvelope:
    """Recommend videos from the linked account signals."""
    request_id = get_request_id()
    if request_id is None:
        raise RuntimeError("Tool invoked outside request context")
    service: RecommendationService = application_state.get().recommendations
    try:
        data = await service.run(principal, max_results=max_results)
    except AppError as exc:
        return RecommendationsEnvelope(
            ok=False, error=exc.to_dict(request_id), data=None, request_id=request_id
        )
    return RecommendationsEnvelope(ok=True, data=data, error=None, request_id=request_id)
