import pytest
from tests.support.account_mcp import account_app
from tests.support.playlist_acceptance import PROPOSALS_PENDING, write_world

from yt_intel.common import AppError
from yt_intel.provider.write import Fault

pytestmark = [pytest.mark.demo, pytest.mark.e2e]


async def test_executor_signup_required_has_zero_writes(tmp_path):
    fault = Fault(op="get_my_channel", kind="signup_required")
    with write_world(tmp_path, faults=(fault,)) as world:
        with pytest.raises(AppError) as exc:
            await world.executor.execute(world.principal, world.snapshot)
        assert exc.value.code == "CHANNEL_REQUIRED"
        assert [name for name, _ in world.provider.log] == ["get_my_channel"]
        assert not world.provider.inner._playlists


@PROPOSALS_PENDING
async def test_real_mcp_no_channel_proposal_is_recoverable(tmp_path):
    async with account_app(tmp_path) as ctx:
        await ctx.connect("alpha")
        result = await ctx.call(
            "alpha",
            "propose_playlist",
            {
                "topic": "optics",
                "max_total_seconds": 7200,
            },
        )
        assert result["error"]["code"] == "CHANNEL_REQUIRED"
        pytest.fail("#126: connect B's no-channel account fixture and assert real write log")
