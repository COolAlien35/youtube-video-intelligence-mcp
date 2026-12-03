"""MCP tool handler for FR-5 two-step MRTR confirmation and execution."""

from typing import Any, Literal

from pydantic import BaseModel

from yt_intel.common import AppError, get_request_id
from yt_intel.common.errors import ApprovalInvalidError
from yt_intel.server.auth import application_state
from yt_intel.services.playlist_proposal import (
    ConfirmRejected,
    ConfirmRoundOne,
    OperationStatusOut,
    PlaylistConfirmService,
)

from .envelope import BoundPrincipal


class ConfirmPlaylistEnvelope(BaseModel):
    ok: bool
    data: ConfirmRoundOne | ConfirmRejected | OperationStatusOut | None
    error: dict[str, Any] | None
    request_id: str


async def confirm_execute_playlist(
    proposal_id: str,
    decision: Literal["approve", "reject"] | None = None,
    approval_handle: str | None = None,
    *,
    principal: BoundPrincipal,
) -> ConfirmPlaylistEnvelope:
    """Issue a confirmation prompt (round 1) or consume approval and execute (round 2)."""
    request_id = get_request_id()
    if request_id is None:
        raise RuntimeError("Tool invoked outside request context")
    service: PlaylistConfirmService = application_state.get().playlist_confirm
    try:
        if decision is None:
            if approval_handle is not None:
                raise ApprovalInvalidError()
            data: ConfirmRoundOne | ConfirmRejected | OperationStatusOut = service.round_one(
                principal, proposal_id, request_id=request_id
            )
        else:
            data = await service.round_two(
                principal,
                proposal_id,
                decision=decision,
                handle=approval_handle,
                request_id=request_id,
            )
    except AppError as exc:
        return ConfirmPlaylistEnvelope(
            ok=False, error=exc.to_dict(request_id), data=None, request_id=request_id
        )
    return ConfirmPlaylistEnvelope(ok=True, data=data, error=None, request_id=request_id)
