"""Real executor fixture and honest proposal-service dependency gate.

The synthetic approved snapshot is for backend component integration only. It
does not simulate B's absent approval service and is never e2e approval evidence.
"""

import hashlib
import importlib.util
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from yt_intel.common import FakeClock, Principal
from yt_intel.config import Settings
from yt_intel.operations.executor import PlaylistExecutor
from yt_intel.operations.models import ApprovedSnapshotCopy
from yt_intel.operations.reconciler import Reconciler
from yt_intel.operations.repo import OperationRepo
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import PrincipalLimiter, QuotaPlanner, QuotaService
from yt_intel.storage import ProposalRecord, get_engine, init_db, session_scope

PROPOSALS_PENDING = pytest.mark.skipif(
    importlib.util.find_spec("yt_intel.services.playlist_proposal") is None,
    reason="#126: B's proposal/approval services and real MCP harness are unpublished",
)


class CallRecorder:
    def __init__(self, provider):
        self.inner = provider
        self.log = []

    def __getattr__(self, name):
        target = getattr(self.inner, name)

        async def call(*args, **kwargs):
            self.log.append((name, dict(kwargs)))
            return await target(*args, **kwargs)

        return call


class FixtureTokens:
    def access_token(self, principal, *, required_scopes):
        return "FAKE_access_token"


@contextmanager
def write_world(tmp_path, *, faults=(), videos=("SYNV_800000", "SYNV_800001", "SYNV_800002")):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        playlist_writes_enabled=True,
        pol_04_open=True,
        pol_05_open=True,
        pol_08_open=True,
    )
    engine = get_engine(settings)
    init_db(engine)
    clock = FakeClock(datetime(2026, 11, 23, tzinfo=UTC))
    principal = Principal("https://fake-issuer.example.invalid", "FAKE_alpha")
    provider = CallRecorder(FixtureWritePlaylistProvider(faults=faults))
    repo = OperationRepo(engine, clock=clock)
    snapshot = ApprovedSnapshotCopy(
        proposal_id="FAKE_proposal",
        principal=principal,
        google_sub="FAKE_google",
        channel_id=f"UC_{principal.key[:20]}",
        title="Synthetic optics",
        description="FAKE_approved_reference",
        privacy="private",
        video_ids=videos,
        digest=hashlib.sha256(json.dumps(videos).encode()).hexdigest(),
    )
    with session_scope(engine) as db:
        db.add(
            ProposalRecord(
                proposal_id=snapshot.proposal_id,
                principal_key=principal.key,
                account_ref=snapshot.google_sub,
                target_channel=snapshot.channel_id,
                title=snapshot.title,
                description=snapshot.description,
                visibility="private",
                digest=snapshot.digest,
                state="APPROVED",
                expires_at=clock.now() + timedelta(minutes=5),
            )
        )
    executor = PlaylistExecutor(
        engine=engine,
        settings=settings,
        provider=provider,
        token_source=FixtureTokens(),
        planner=QuotaPlanner(QuotaService(engine, settings, clock=clock)),
        limiter=PrincipalLimiter(engine, settings, clock=clock),
        repo=repo,
        clock=clock,
    )

    async def no_sleep(seconds):
        return None

    try:
        yield SimpleNamespace(
            engine=engine,
            settings=settings,
            clock=clock,
            principal=principal,
            provider=provider,
            repo=repo,
            snapshot=snapshot,
            executor=executor,
            reconciler=Reconciler(
                engine=engine, settings=settings, provider=provider, repo=repo, sleep=no_sleep
            ),
        )
    finally:
        engine.dispose()
