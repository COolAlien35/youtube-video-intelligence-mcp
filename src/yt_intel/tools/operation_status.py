"""MCP tool handler for FR-5 operation status and reconciliation-gated resume."""

from typing import Any

from pydantic import BaseModel

from yt_intel.common import AppError, get_request_id
from yt_intel.server.auth import application_state
from yt_intel.services.playlist_proposal import OperationStatusOut, get_or_resume_operation

from .envelope import BoundPrincipal


class OperationStatusEnvelope(BaseModel):
    ok: bool
    data: OperationStatusOut | None
    error: dict[str, Any] | None
    request_id: str


async def operation_status(
    operation_id: str,
    resume: bool = False,
    *,
    principal: BoundPrincipal,
) -> OperationStatusEnvelope:
    """Read the status of a principal-scoped playlist operation (optionally resuming)."""
    request_id = get_request_id()
    if request_id is None:
        raise RuntimeError("Tool invoked outside request context")
    state = application_state.get()
    try:
        data = await get_or_resume_operation(
            principal,
            operation_id,
            resume=resume,
            op_repo=state.operation_repo,
            reconciler=state.playlist_reconciler,
            executor=state.playlist_executor,
        )
    except AppError as exc:
        return OperationStatusEnvelope(
            ok=False, error=exc.to_dict(request_id), data=None, request_id=request_id
        )
    return OperationStatusEnvelope(ok=True, data=data, error=None, request_id=request_id)
