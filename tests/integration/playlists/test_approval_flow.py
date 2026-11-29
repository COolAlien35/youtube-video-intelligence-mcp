import pytest
from tests.support.playlist_acceptance import PROPOSALS_PENDING

from yt_intel.common import AppError

pytestmark = [pytest.mark.security, PROPOSALS_PENDING]


@pytest.mark.parametrize("seconds,expired", [(299, False), (300, True), (301, True)])
async def test_five_minute_single_use_boundary_with_clock(proposal_flow, seconds, expired):
    flow = proposal_flow
    draft = await flow.propose()
    handle = flow.repo.issue_approval(flow.principal, draft.proposal_id)
    flow.clock.advance(seconds)
    if expired:
        with pytest.raises(AppError):
            flow.repo.consume_approval(flow.principal, draft.proposal_id, handle.handle)
    else:
        flow.repo.consume_approval(flow.principal, draft.proposal_id, handle.handle)
        with pytest.raises(AppError):
            flow.repo.consume_approval(flow.principal, draft.proposal_id, handle.handle)


async def test_issue_and_consume_in_one_request_is_rejected_and_not_logged(proposal_flow, caplog):
    flow = proposal_flow
    result = await flow.issue_and_consume_same_request()
    assert not result["ok"] and flow.write_log == []
    assert flow.last_handle not in caplog.text
    assert flow.last_token not in caplog.text
