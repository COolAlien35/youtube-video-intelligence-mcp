"""Unit and integration tests for delete_data (IF-11)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from tests.support.account_mcp import account_app

from yt_intel.common import Principal
from yt_intel.common.errors import ProposalNotFoundError
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot

if TYPE_CHECKING:
    from pathlib import Path


async def test_delete_data_requires_confirm_and_isolates_principals(tmp_path: Path) -> None:
    async with account_app(tmp_path) as ctx:
        await ctx.connect("alpha")
        await ctx.connect("beta")
        alpha = Principal(ctx.issuer.issuer, "alpha")
        beta = Principal(ctx.issuer.issuer, "beta")

        repo = ProposalRepo(ctx.engine)
        snap_a = ProposalSnapshot(
            title="Alpha Mix",
            description="d",
            privacy="private",
            video_ids=("SYNV_000001",),
            constraints=PlaylistConstraints(topic="optics", max_total_seconds=3600),
            channel_id="UC_a",
            google_sub="alpha",
        )
        snap_b = ProposalSnapshot(
            title="Beta Mix",
            description="d",
            privacy="private",
            video_ids=("SYNV_000002",),
            constraints=PlaylistConstraints(topic="optics", max_total_seconds=3600),
            channel_id="UC_b",
            google_sub="beta",
        )
        prop_a = repo.create_draft(alpha, snap_a)
        prop_b = repo.create_draft(beta, snap_b)

        # Without confirm=true, refused
        unconfirmed = await ctx.call(
            "alpha", "delete_data", {"confirm": False}, require_envelope=False
        )
        assert unconfirmed["ok"] is False
        assert unconfirmed["error"]["code"] == "INVALID_INPUT"

        # With confirm=true, alpha's data is purged and beta's data is untouched
        deleted = await ctx.call("alpha", "delete_data", {"confirm": True})
        assert deleted["ok"] is True
        assert deleted["data"]["status"] == "completed"
        assert deleted["data"]["revoked_accounts"] == 1
        assert "YouTube" in deleted["data"]["note"]
        with pytest.raises(ProposalNotFoundError):
            repo.get(alpha, prop_a.proposal_id)

        # Beta's proposal is untouched
        assert repo.get(beta, prop_b.proposal_id).snapshot.title == "Beta Mix"
        assert prop_a.proposal_id != prop_b.proposal_id

        # Idempotent second call
        again = await ctx.call("alpha", "delete_data", {"confirm": True})
        assert again["ok"] is True
        assert again["data"]["purged_proposals"] == 0
