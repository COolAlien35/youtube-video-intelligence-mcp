import pytest
from tests.support.playlist_acceptance import CallRecorder, write_world

from yt_intel.common import AppError
from yt_intel.provider.write import Fault
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider

pytestmark = [pytest.mark.demo, pytest.mark.e2e]


async def test_executor_signup_required_has_zero_writes(tmp_path):
    fault = Fault(op="get_my_channel", kind="signup_required")
    with write_world(tmp_path, faults=(fault,)) as world:
        with pytest.raises(AppError) as exc:
            await world.executor.execute(world.principal, world.snapshot)
        assert exc.value.code == "CHANNEL_REQUIRED"
        assert [name for name, _ in world.provider.log] == ["get_my_channel"]
        assert not world.provider.inner._playlists


async def test_real_mcp_no_channel_proposal_is_recoverable(proposal_flow):
    flow = proposal_flow
    await flow.ensure_connected("alpha")
    no_channel_provider = CallRecorder(
        FixtureWritePlaylistProvider(faults=(Fault(op="get_my_channel", kind="signup_required"),))
    )
    flow.write_provider = no_channel_provider
    flow.proposal_service._write = no_channel_provider
    flow.confirm_service._write = no_channel_provider
    flow.executor._provider = no_channel_provider
    result = await flow.mcp_call_as(
        flow.principal,
        "propose_playlist",
        {
            "topic": "optics",
            "max_total_seconds": 7200,
        },
    )
    assert not result["ok"]
    assert result["error"]["code"] == "CHANNEL_REQUIRED"
    assert flow.write_log == []
