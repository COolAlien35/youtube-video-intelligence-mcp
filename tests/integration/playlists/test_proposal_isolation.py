import pytest
from tests.support.playlist_acceptance import PROPOSALS_PENDING

from yt_intel.common import AppError

pytestmark = [pytest.mark.security, PROPOSALS_PENDING]


async def test_foreign_principal_cannot_read_approve_consume_or_get_operation(proposal_flow):
    flow = proposal_flow
    draft = await flow.propose()
    approval = flow.repo.issue_approval(flow.principal, draft.proposal_id)
    for action in (
        lambda: flow.repo.get(flow.other_principal, draft.proposal_id),
        lambda: flow.repo.issue_approval(flow.other_principal, draft.proposal_id),
        lambda: flow.repo.consume_approval(
            flow.other_principal, draft.proposal_id, approval.handle
        ),
    ):
        with pytest.raises(AppError):
            action()
    assert flow.write_log == []
    result = await flow.mcp_call_as(
        flow.other_principal,
        "operation_status",
        {
            "operation_id": flow.foreign_operation_id,
        },
    )
    assert not result["ok"] and not result.get("data")


async def test_scope_mutation_is_detected_by_foreign_read_oracle(proposal_flow, monkeypatch):
    flow = proposal_flow
    draft = await flow.propose()
    original = flow.repo.get
    monkeypatch.setattr(flow.repo, "get", lambda principal, key: original(flow.principal, key))
    with pytest.raises(AssertionError), pytest.raises(AppError):
        flow.repo.get(flow.other_principal, draft.proposal_id)
