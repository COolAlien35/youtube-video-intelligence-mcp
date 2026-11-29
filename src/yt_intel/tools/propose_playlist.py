"""MCP tool handler for FR-5 playlist proposal previews (zero writes)."""

from typing import Any

from pydantic import BaseModel

from yt_intel.common import AppError, get_request_id
from yt_intel.server.auth import application_state
from yt_intel.services.playlist_proposal import (
    PlaylistProposalService,
    ProposalPreview,
    ProposalRequest,
)

from .envelope import BoundPrincipal


class ProposePlaylistEnvelope(BaseModel):
    ok: bool
    data: ProposalPreview | None
    error: dict[str, Any] | None
    request_id: str


async def propose_playlist(
    topic: str,
    max_total_seconds: int,
    max_video_seconds: int | None = None,
    language: str | None = None,
    visibility: str = "private",
    seed: str | None = None,
    max_items: int = 10,
    *,
    principal: BoundPrincipal,
) -> ProposePlaylistEnvelope:
    """Preview a playlist subject to the supplied duration and language constraints."""
    request_id = get_request_id()
    if request_id is None:
        raise RuntimeError("Tool invoked outside request context")
    service: PlaylistProposalService = application_state.get().playlist_proposal
    req = ProposalRequest(
        topic=topic,
        max_total_seconds=max_total_seconds,
        max_video_seconds=max_video_seconds,
        language=language,
        visibility=visibility,
        seed=seed,
        max_items=max_items,
    )
    try:
        data = await service.propose(principal, req)
    except AppError as exc:
        return ProposePlaylistEnvelope(
            ok=False, error=exc.to_dict(request_id), data=None, request_id=request_id
        )
    return ProposePlaylistEnvelope(ok=True, data=data, error=None, request_id=request_id)
