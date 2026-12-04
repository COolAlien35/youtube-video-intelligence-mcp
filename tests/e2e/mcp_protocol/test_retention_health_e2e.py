"""End-to-end startup recovery, retention cleanup, and /healthz + /readyz lifecycle test."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import httpx2 as httpx
import pytest
from tests.support.b_auth import FakeIssuer

from yt_intel.common import Principal
from yt_intel.config import Settings
from yt_intel.operations.models import ApprovedSnapshotCopy, ItemOutcome, OperationState
from yt_intel.operations.repo import OperationRepo
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.proposals import ProposalRepo, ProposalSnapshot, ProposalState
from yt_intel.server.app import create_app
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import CacheEntryRecord, DeletionRequestRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.e2e


async def test_e2e_lifespan_recovery_retention_cleanup_and_readiness(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "e2e_ops",
        recovery_on_start=True,
    )
    engine = get_engine(settings)
    init_db(engine)

    alice = Principal("https://issuer.example", "alice")
    bob = Principal("https://issuer.example", "bob")
    now = datetime.now(UTC)

    # Seed pre-restart database artifacts across recovery and retention windows:
    # 1) Interrupted CREATING/INSERTING operation (should become OUTCOME_UNCERTAIN)
    # 2) Expired proposal (should transition to EXPIRED)
    # 3) 31-day-old cache entry (should be purged by 30d window)
    # 4) Pending deletion request for Bob (should complete & purge Bob's cache)
    prop_repo = ProposalRepo(engine)
    op_repo = OperationRepo(engine)
    snap = ProposalSnapshot(
        title="Recovery Playlist",
        description="Desc",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        constraints=PlaylistConstraints(max_total_seconds=600),
        channel_id="UC_ALICE",
        google_sub="sub_alice",
    )
    active_prop = prop_repo.create_draft(alice, snap)
    spec = ApprovedSnapshotCopy(
        proposal_id=active_prop.proposal_id,
        principal=alice,
        google_sub="sub_alice",
        channel_id="UC_ALICE",
        title="Recovery Playlist",
        description="Desc",
        privacy="private",
        video_ids=("dQw4w9WgXcQ",),
        digest=active_prop.digest,
    )
    op = op_repo.create(alice, spec, planned_units=100)
    op_repo.journal_intent(alice, op.operation_id, position=0)

    expired_prop = ProposalRepo(engine, approval_ttl_seconds=-10).create_draft(alice, snap)

    with session_scope(engine) as session:
        session.add(
            CacheEntryRecord(
                principal_key=alice.key,
                category="video",
                canonical_resource_id="old_video_31d",
                account_ref=None,
                fetched_at=now - timedelta(days=31),
                expires_at=now + timedelta(days=1),
                payload='{"stale": true}',
            )
        )
        session.add(
            CacheEntryRecord(
                principal_key=bob.key,
                category="video",
                canonical_resource_id="bob_video",
                account_ref=None,
                fetched_at=now,
                expires_at=now + timedelta(days=1),
                payload='{"bob": true}',
            )
        )
        session.add(
            DeletionRequestRecord(
                request_id=f"del_{uuid.uuid4().hex[:8]}",
                principal_key=bob.key,
                requested_at=now - timedelta(days=8),
                deadline=now - timedelta(days=1),
                progress="pending",
            )
        )

    issuer = FakeIssuer()
    app = create_app(settings, verifier=issuer.verifier())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost:8000"
        ) as client,
    ):
        assert (await client.get("/healthz")).status_code == 200
        rz = await client.get("/readyz")
        assert rz.status_code == 200
        assert rz.json() == {"status": "ok", "live_youtube": "disabled"}

        reloaded_op = op_repo.get_status(alice, op.operation_id)
        assert reloaded_op.state is OperationState.OUTCOME_UNCERTAIN
        assert reloaded_op.items[0].outcome is ItemOutcome.UNCERTAIN

        assert prop_repo.get(alice, expired_prop.proposal_id).state is ProposalState.EXPIRED

        with session_scope(app.state.engine) as session:
            assert session.query(CacheEntryRecord).count() == 0
            bob_del = session.query(DeletionRequestRecord).filter_by(principal_key=bob.key).one()
            assert bob_del.progress == "completed"
