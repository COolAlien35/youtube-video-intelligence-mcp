"""Actual repo/MCP adapter required; no in-test approval state machine substitute."""

import pytest

from yt_intel.common import AppError

pytestmark = [pytest.mark.demo, pytest.mark.e2e]


@pytest.mark.parametrize(
    "changes",
    [
        {"title": "Synthetic revised title"},
        {"privacy": "unlisted"},
        {"channel_id": "UCSYN0000000000000000801"},
        {"video_ids": ("SYNV_800001", "SYNV_800000")},
        {"video_ids": ("SYNV_800002",)},
        {"privacy": "invalid"},
    ],
)
async def test_each_edit_invalidates_issued_handle_and_prevents_writes(proposal_flow, changes):
    flow = proposal_flow
    draft = await flow.propose()
    approval = flow.repo.issue_approval(flow.principal, draft.proposal_id)
    try:
        flow.repo.edit(flow.principal, draft.proposal_id, changes)
    except AppError:
        assert changes == {"privacy": "invalid"}
        assert flow.repo.get(flow.principal, draft.proposal_id).state.value == "PROPOSED"
    else:
        assert flow.repo.get(flow.principal, draft.proposal_id).state.value == "SUPERSEDED"
    with pytest.raises(AppError):
        flow.repo.consume_approval(flow.principal, draft.proposal_id, approval.handle)
    assert flow.write_log == []
