"""Demo A component evidence plus a visibly blocked real-MCP approval gate."""

import json
from pathlib import Path

import pytest
from tests.support.account_mcp import account_app
from tests.support.playlist_acceptance import PROPOSALS_PENDING, write_world

from yt_intel.operations.models import OperationState
from yt_intel.playlists import PlaylistCandidate, PlaylistConstraints, filter_candidates

pytestmark = [pytest.mark.demo, pytest.mark.e2e]


async def test_constraints_to_real_executor_component(tmp_path):
    root = Path(__file__).resolve().parents[1] / "fixtures/playlists"
    candidates = [
        PlaylistCandidate(**row) for row in json.loads((root / "candidates.json").read_text())
    ]
    limits = PlaylistConstraints(max_total_seconds=7200, max_video_seconds=1200, language="en")
    # Put invalid/unknown records ahead of the valid exact-total records so the
    # literal Demo A exclusion reasons are observed before total cap is full.
    from dataclasses import replace

    candidates = [
        replace(
            item,
            relevance=200
            if item.duration_seconds is None or item.language in {None, "und"}
            else item.relevance,
        )
        for item in candidates
    ]
    result = filter_candidates(candidates, limits)
    assert result.total_known_seconds <= 7200
    reasons = {reason for _, reason in result.excluded}
    assert {"duration_unknown", "language_unknown", "video_too_long"} <= reasons
    videos = tuple(item.video_id for item in result.selected)
    with write_world(tmp_path, videos=videos) as world:
        assert world.provider.log == []
        # This is an explicit backend approved fixture, not B's approval flow.
        status = await world.executor.execute(world.principal, world.snapshot)
        assert status.state == OperationState.COMPLETED
        writes = [
            row
            for row in world.provider.log
            if row[0] in {"create_playlist", "insert_playlist_item"}
        ]
        assert [name for name, _ in writes] == ["create_playlist"] + ["insert_playlist_item"] * len(
            videos
        )
        assert [
            args["video_id"] for name, args in writes if name == "insert_playlist_item"
        ] == list(videos)


@PROPOSALS_PENDING
async def test_real_mcp_proposal_and_round_one_have_zero_writes(tmp_path):
    async with account_app(tmp_path) as ctx:
        await ctx.connect("alpha")
        preview = await ctx.call(
            "alpha",
            "propose_playlist",
            {
                "topic": "optics",
                "max_total_seconds": 7200,
                "max_video_seconds": 1200,
                "language": "en",
            },
        )
        assert preview["ok"], preview
        # B must expose its actual MRTR harness and write provider here before
        # this scenario can establish round-one/round-two no-write evidence.
        pytest.fail("#126: bind B's real confirmation-round harness and write call log")
