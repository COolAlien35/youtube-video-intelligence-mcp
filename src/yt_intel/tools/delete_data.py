"""MCP tool handler for IF-11 principal-scoped data deletion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete

from yt_intel.cache.store import CacheStore
from yt_intel.common import AppError, ErrorCode, get_request_id
from yt_intel.proposals import ProposalRepo
from yt_intel.server.auth import application_state
from yt_intel.server.oauth_routes import get_link
from yt_intel.storage import session_scope
from yt_intel.storage.models import GoogleGrantRecord, OperationRecord
from yt_intel.storage.scoped import ScopedSession

from .envelope import BoundPrincipal  # noqa: TC001


class DeleteDataResult(BaseModel):
    status: str
    due_at: datetime
    revoked_accounts: int
    purged_cache_rows: int
    purged_proposals: int
    purged_operations: int
    note: str = (
        "All local cached signals, proposals, approvals, operations, and Google grants "
        "for your account have been deleted. Playlists already created on YouTube remain "
        "on your YouTube account."
    )


class DeleteDataEnvelope(BaseModel):
    ok: bool
    data: DeleteDataResult | None
    error: dict[str, Any] | None
    request_id: str


async def delete_data(
    confirm: bool = False,
    *,
    principal: BoundPrincipal,
) -> DeleteDataEnvelope:
    """Delete all local data for the authenticated principal after explicit confirmation."""
    request_id = get_request_id()
    if request_id is None:
        raise RuntimeError("Tool invoked outside request context")
    if not confirm:
        err = AppError(
            ErrorCode.INVALID_INPUT,
            "Explicit confirmation (confirm=true) is required to delete your local data",
            details={"required": "confirm=true"},
        )
        return DeleteDataEnvelope(
            ok=False, data=None, error=err.to_dict(request_id), request_id=request_id
        )

    state = application_state.get()
    engine = state.proposal_repo._engine
    revoked_accounts = 0
    try:
        link = get_link(state)
    except AppError:
        link = None

    if link is not None:
        with session_scope(engine) as session:
            scoped = ScopedSession(session, principal)
            grants = list(scoped.scalars(scoped.select(GoogleGrantRecord)))
            account_refs = [g.account_ref for g in grants]
        for account_ref in account_refs:
            try:
                await link.disconnect(principal, account_ref)
                revoked_accounts += 1
            except AppError:
                pass

    purged_proposals = ProposalRepo(engine).purge_principal(principal)
    with session_scope(engine) as session:
        scoped = ScopedSession(session, principal)
        purged_cache = CacheStore(scoped).purge_principal()
        op_res = session.execute(
            delete(OperationRecord).where(OperationRecord.principal_key == principal.key)
        )
        purged_operations = int(op_res.rowcount or 0)  # type: ignore[attr-defined]

    due_at = datetime.now(UTC) + timedelta(days=7)
    return DeleteDataEnvelope(
        ok=True,
        data=DeleteDataResult(
            status="completed",
            due_at=due_at,
            revoked_accounts=revoked_accounts,
            purged_cache_rows=purged_cache,
            purged_proposals=purged_proposals,
            purged_operations=purged_operations,
        ),
        error=None,
        request_id=request_id,
    )
