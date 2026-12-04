"""Real proposal/MRTR/MCP acceptance adapter backed by B's and A's production components."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
from mcp.client import ClientSession
from mcp.client.streamable_http import streamable_http_client

from tests.support.account_mcp import ROOT, account_provider
from tests.support.fake_issuer import FakeIssuer
from tests.support.playlist_acceptance import CallRecorder
from yt_intel.common import FakeClock, Principal
from yt_intel.config import Settings
from yt_intel.google_oauth.fake import FakeGoogleOAuth
from yt_intel.operations.executor import PlaylistExecutor
from yt_intel.operations.reconciler import Reconciler
from yt_intel.operations.repo import OperationRepo
from yt_intel.playlists.constraints import PlaylistConstraints
from yt_intel.policy.ledger import ComplianceLedger
from yt_intel.proposals.repo import ProposalRepo
from yt_intel.proposals.snapshot import ProposalSnapshot
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import PrincipalLimiter, QuotaPlanner, QuotaService
from yt_intel.security.crypto import KeyRing
from yt_intel.server.app import create_app
from yt_intel.server.auth import JwtVerifier
from yt_intel.server.grant_binding import StoredGrants
from yt_intel.server.oauth_routes import GoogleLink
from yt_intel.services.channel_ranking import VideoRankingEngine
from yt_intel.services.playlist_proposal import (
    PlaylistConfirmService,
    PlaylistProposalService,
)
from yt_intel.storage import GrantRepo, ScopedSession, get_engine, init_db, session_scope

if TYPE_CHECKING:
    from pathlib import Path

ORIGIN = "http://localhost:8000"


class ProposalFlowAdapter:
    """Acceptance adapter binding real ProposalRepo, services, and MCP."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.clock = FakeClock(datetime(2026, 11, 23, tzinfo=UTC))
        self.issuer = FakeIssuer()
        self.settings = Settings(
            _env_file=None,
            data_dir=tmp_path,
            google_redirect_uri=ORIGIN + "/oauth/google/callback",
            max_workflow_starts_per_minute=100,
            playlist_writes_enabled=True,
            pol_04_open=True,
            pol_05_open=True,
            pol_08_open=True,
        )
        self.engine = get_engine(self.settings)
        init_db(self.engine)
        self.google = FakeGoogleOAuth(self.settings.google_redirect_uri)
        self.ledger = ComplianceLedger(self.engine)
        self.link = GoogleLink(
            self.google,
            KeyRing({1: secrets.token_bytes(32)}, active_version=1),
            StoredGrants(self.engine),
            lambda event, p: self.ledger.record(event, principal=p),
        )
        self.verifier = JwtVerifier(self.issuer.issuer, "FAKE_audience", lambda: self.issuer.jwks)
        self.read_provider = account_provider(
            {
                "alpha": ROOT / "account/set_a",
                "beta": ROOT / "account/set_b",
            }
        )
        self.write_provider = CallRecorder(FixtureWritePlaylistProvider())
        self.repo = ProposalRepo(
            self.engine,
            clock=self.clock,
            approval_ttl_seconds=self.settings.approval_ttl_seconds,
        )
        self.op_repo = OperationRepo(self.engine, clock=self.clock)
        self.quota_service = QuotaService(self.engine, self.settings, clock=self.clock)
        self.planner = QuotaPlanner(self.quota_service)
        self.limiter = PrincipalLimiter(self.engine, self.settings, clock=self.clock)
        self.reconciler = Reconciler(
            engine=self.engine,
            settings=self.settings,
            provider=self.write_provider,
            repo=self.op_repo,
        )

        class _TokenSource:
            def __init__(self, engine: Any) -> None:
                self._engine = engine

            def access_token(self, principal: Principal, *, required_scopes: Any = ()) -> str:
                with session_scope(self._engine) as session:
                    grant = GrantRepo(ScopedSession(session, principal)).get(principal)
                    if not grant or grant.status != "active":
                        raise RuntimeError("Missing grant")
                return "FAKE_access_token"

        self.token_source = _TokenSource(self.engine)
        self.executor = PlaylistExecutor(
            engine=self.engine,
            settings=self.settings,
            provider=self.write_provider,
            token_source=self.token_source,
            planner=self.planner,
            limiter=self.limiter,
            repo=self.op_repo,
            proposals=self.repo,
            clock=self.clock,
        )
        self.proposal_service = PlaylistProposalService(
            settings=self.settings,
            read_provider=self.read_provider,
            write_provider=self.write_provider,
            token_source=self.token_source,
            planner=self.planner,
            limiter=self.limiter,
            repo=self.repo,
            ranking=VideoRankingEngine(),
        )
        self.confirm_service = PlaylistConfirmService(
            repo=self.repo,
            executor=self.executor,
            write_provider=self.write_provider,
        )
        self.principal = Principal(self.issuer.issuer, "alpha")
        self.other_principal = Principal(self.issuer.issuer, "beta")
        self.last_handle = "UNUSED_HANDLE_SENTINEL"
        self.last_token = "UNUSED_TOKEN_SENTINEL"  # noqa: S105
        self.foreign_operation_id = "op_foreign_nonexistent"
        self._connected: set[str] = set()

    def _build_app(self) -> Any:
        app = create_app(
            self.settings,
            verifier=self.verifier,
            google_link=self.link,
            clock=self.clock,
        )
        return app

    def _bind_app_state(self, app: Any) -> None:
        app.state.engagement.provider = self.read_provider
        app.state.engagement.loader.provider = self.read_provider
        app.state.recommendations._provider = self.read_provider
        app.state.proposal_repo = self.repo
        app.state.operation_repo = self.op_repo
        app.state.playlist_reconciler = self.reconciler
        app.state.playlist_executor = self.executor
        app.state.playlist_proposal = self.proposal_service
        app.state.playlist_confirm = self.confirm_service

    def close(self) -> None:
        self.engine.dispose()

    async def ensure_connected(self, subject: str) -> None:
        if subject in self._connected:
            return
        app = self._build_app()
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
            ) as browser,
        ):
            self._bind_app_state(app)
            response = await browser.get(
                "/oauth/google/start",
                headers={"Authorization": "Bearer " + self.issuer.mint(subject)},
            )
            query = parse_qs(urlsplit(response.headers["location"]).query)
            code = self.google.authorize(query["code_challenge"][0], "user_" + subject)
            cb = await browser.get(
                "/oauth/google/callback",
                params={"code": code, "state": query["state"][0]},
            )
            assert cb.status_code == 200
        self._connected.add(subject)

    @property
    def write_log(self) -> list[tuple[str, dict[str, Any]]]:
        return [
            row
            for row in self.write_provider.log
            if row[0] in {"create_playlist", "insert_playlist_item"}
        ]

    async def propose(self, principal: Principal | None = None) -> Any:
        target = principal or self.principal
        await self.ensure_connected(target.subject)
        snapshot = ProposalSnapshot(
            title="Synthetic optics",
            description="Synthetic acceptance draft",
            privacy="private",
            video_ids=("SYNV_800000", "SYNV_800001"),
            constraints=PlaylistConstraints(topic="optics", max_total_seconds=7200),
            channel_id=f"UC_{target.key[:20]}",
            google_sub=f"user_{target.subject}",
        )
        return self.repo.create_draft(target, snapshot, warnings=())

    async def mcp_call_as(
        self,
        principal: Principal,
        tool_name: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        token = self.issuer.mint(principal.subject)
        app = self._build_app()
        async with app.router.lifespan_context(app):
            self._bind_app_state(app)
            async with (
                httpx2.AsyncClient(
                    transport=httpx2.ASGITransport(app),
                    base_url=ORIGIN,
                    headers={"Authorization": f"Bearer {token}"},
                ) as client,
                streamable_http_client(ORIGIN + "/mcp", http_client=client) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                result = await session.call_tool(tool_name, args)
                assert result.structured_content is not None, result.content
                return result.structured_content

    async def issue_and_consume_same_request(self) -> dict[str, Any]:
        draft = await self.propose(self.principal)
        handle = self.repo.issue_approval(self.principal, draft.proposal_id)
        self.last_handle = handle.handle
        self.last_token = self.issuer.mint(self.principal.subject)
        return await self.mcp_call_as(
            self.principal,
            "confirm_execute_playlist",
            {
                "proposal_id": draft.proposal_id,
                "decision": None,
                "approval_handle": handle.handle,
            },
        )

    async def run_as(self, principal: Principal) -> dict[str, Any]:
        await self.ensure_connected(principal.subject)
        proposal = await self.mcp_call_as(
            principal,
            "propose_playlist",
            {
                "topic": "optics",
                "max_total_seconds": 7200,
                "title": f"Playlist for {principal.subject}",
            },
        )
        assert proposal["ok"], proposal
        proposal_id = proposal["data"]["proposal_id"]
        round1 = await self.mcp_call_as(
            principal,
            "confirm_execute_playlist",
            {"proposal_id": proposal_id},
        )
        assert round1["ok"], round1
        return {
            "principal": principal,
            "proposal_id": proposal_id,
            "handle": round1["data"]["approval_handle"],
            "proposal": proposal["data"],
        }

    def assert_no_cross_user_reads_or_cache_hits(
        self, a: dict[str, Any], b: dict[str, Any]
    ) -> None:
        assert a["proposal_id"] != b["proposal_id"]
        assert a["handle"] != b["handle"]
        a_draft = self.repo.get(self.principal, a["proposal_id"])
        b_draft = self.repo.get(self.other_principal, b["proposal_id"])
        assert a_draft.snapshot.google_sub != b_draft.snapshot.google_sub

    async def assert_foreign_handles_denied(self) -> None:
        draft_a = await self.propose(self.principal)
        handle_a = self.repo.issue_approval(self.principal, draft_a.proposal_id)
        denied = await self.mcp_call_as(
            self.other_principal,
            "confirm_execute_playlist",
            {
                "proposal_id": draft_a.proposal_id,
                "decision": "approve",
                "approval_handle": handle_a.handle,
            },
        )
        assert not denied["ok"]
        assert denied["error"]["code"] == "PROPOSAL_NOT_FOUND"

    async def assert_deleting_b_preserves_a(self) -> None:
        draft_a = await self.propose(self.principal)
        deleted = await self.mcp_call_as(
            self.other_principal,
            "delete_data",
            {"confirm": True},
        )
        assert deleted["ok"], deleted
        preserved = self.repo.get(self.principal, draft_a.proposal_id)
        assert preserved.proposal_id == draft_a.proposal_id
