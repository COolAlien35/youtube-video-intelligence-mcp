import pytest

from yt_intel.common import AppError
from yt_intel.common.ids import ChannelRef


async def test_call_arguments_are_snapshots_and_reset(fixture_provider):
    ids = ["SYNV_000001"]
    await fixture_provider.get_videos(ids)
    ids.clear()
    assert fixture_provider.call_log == [("get_videos", {"video_ids": ("SYNV_000001",)})]
    assert fixture_provider.calls == {"get_videos": 1}
    fixture_provider.reset_calls()
    assert not fixture_provider.call_log and not fixture_provider.calls
    with pytest.raises(AppError):
        await fixture_provider.get_videos(["SYNV_000001"] * 51)
    assert not fixture_provider.calls


async def test_channel_search_and_case_exactness(fixture_provider):
    channel = await fixture_provider.resolve_channel(ChannelRef("handle", "@SYN_studio_0"))
    assert channel and channel.handle == "@syn_studio_0"
    assert not (await fixture_provider.search_channels("unknown")).channel_ids
