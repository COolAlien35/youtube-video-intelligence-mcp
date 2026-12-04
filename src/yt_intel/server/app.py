import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import and_, func, inspect, select, text

from yt_intel import __version__
from yt_intel.account.loader import AccountSignalsLoader
from yt_intel.common import AppError, Principal
from yt_intel.common.clock import Clock
from yt_intel.common.errors import ReauthorizationRequiredError
from yt_intel.common.logging import configure_logging
from yt_intel.config import Settings, get_settings, validate_settings
from yt_intel.operations import OperationRepo, PlaylistExecutor, Reconciler
from yt_intel.ops import RecoveryScan
from yt_intel.proposals import ProposalRepo
from yt_intel.provider.factory import build_provider
from yt_intel.provider.write_fixture import FixtureWritePlaylistProvider
from yt_intel.quota import PrincipalLimiter, QuotaPlanner, QuotaService
from yt_intel.retention import RetentionRunner
from yt_intel.services.account_signal_adapter import AccountSignalAdapter
from yt_intel.services.channel_ranking import RankingEngine, VideoRankingEngine
from yt_intel.services.engagement import EngagementService
from yt_intel.services.engagement_fixture import FixtureSignalsLoader
from yt_intel.services.playlist_proposal import (
    PlaylistConfirmService,
    PlaylistProposalService,
)
from yt_intel.services.recommendations import RecommendationService
from yt_intel.services.similar_channels import ChannelResultCache, SimilarChannelsService
from yt_intel.services.similar_videos import SimilarVideosService
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.grants import GrantRepo
from yt_intel.storage.models import DeletionRequestRecord
from yt_intel.storage.scoped import ScopedSession
from yt_intel.tools.registry import register_tools

from .auth import AuthMiddleware, JwtVerifier
from .errors import handle_app_error
from .grant_binding import configured_link
from .oauth_routes import GoogleLink, install_routes
from .origin import OriginMiddleware
from .request_id import RequestIDMiddleware


def create_app(
    settings: Settings | None = None,
    *,
    verifier: JwtVerifier | None = None,
    google_link: GoogleLink | None = None,
    account_loader: AccountSignalsLoader | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    config = get_settings() if settings is None else settings
    validate_settings(config)
    configure_logging(config.log_level)
    # RequestIDMiddleware emits path-only access logs. OAuth query strings are private.
    logging.getLogger("uvicorn.access").disabled = True
    server: MCPServer[None] = MCPServer("YouTube Video Intelligence", version=__version__)
    register_tools(server)
    loopback = ["localhost", "127.0.0.1", "[::1]"]
    hosts = loopback + [f"{host}:*" for host in loopback]
    if config.fixture_demo_origin:
        hosts.append(urlsplit(config.fixture_demo_origin).netloc)
    if config.google_redirect_uri:
        callback = urlsplit(config.google_redirect_uri)
        if (
            callback.path != "/oauth/google/callback"
            or callback.query
            or callback.fragment
            or callback.username is not None
            or not callback.hostname
        ):
            raise ValueError("google_redirect_uri must point exactly to /oauth/google/callback")
        hosts.append(callback.netloc)
    transport = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=hosts,
            allowed_origins=config.allowed_origins,
        ),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with (
            configured_link(config, google_link) as link,
            transport.router.lifespan_context(transport),
        ):
            app.state.google_link = link
            engine = get_engine(config)
            retention_task: asyncio.Task[None] | None = None
            try:
                init_db(engine)
                app.state.engine = engine
                app.state.settings = config
                if config.recovery_on_start:
                    RecoveryScan(
                        engine,
                        clock=clock,
                        approval_ttl_seconds=config.approval_ttl_seconds,
                    ).run()
                retention_runner = RetentionRunner(engine, config, clock=clock)
                app.state.retention_runner = retention_runner
                retention_runner.run_once()

                async def _retention_loop() -> None:
                    while True:
                        await asyncio.sleep(config.retention_interval_seconds)
                        retention_runner.run_once()

                retention_task = asyncio.create_task(_retention_loop())
                provider = build_provider(config)
                planner = QuotaPlanner(QuotaService(engine, config))
                limiter = PrincipalLimiter(engine, config)
                app.state.engagement = EngagementService(
                    AccountSignalAdapter(account_loader, engine=engine, link=link)
                    if account_loader is not None
                    else FixtureSignalsLoader(engine, link, provider, planner, config),
                    provider,
                    engine,
                    planner,
                    limiter,
                    link.lock if link else None,
                )
                app.state.similar_videos = SimilarVideosService(
                    provider, planner, limiter, engine, VideoRankingEngine()
                )
                app.state.similar_channels = SimilarChannelsService(
                    provider,
                    planner,
                    limiter,
                    ChannelResultCache(engine),
                    RankingEngine(),
                )
                app.state.recommendations = RecommendationService(
                    engine,
                    link,
                    provider,
                    planner,
                    limiter,
                    config,
                    VideoRankingEngine(),
                )

                class _GrantTokenSource:
                    def access_token(
                        self, principal: Principal, *, required_scopes: Sequence[str] = ()
                    ) -> str:
                        with session_scope(engine) as session:
                            grant = GrantRepo(ScopedSession(session, principal)).get(principal)
                            if not grant or grant.status != "active":
                                raise ReauthorizationRequiredError()
                            granted = set(grant.granted_scopes.split())
                            if any(scope not in granted for scope in required_scopes):
                                raise ReauthorizationRequiredError()
                            if not grant.nonce or not grant.ciphertext or grant.key_version is None:
                                raise ReauthorizationRequiredError()
                        return "fixture-access-token"

                write_provider = FixtureWritePlaylistProvider()
                proposal_repo = ProposalRepo(
                    engine, approval_ttl_seconds=config.approval_ttl_seconds
                )
                op_repo = OperationRepo(engine)
                reconciler = Reconciler(
                    engine=engine, settings=config, provider=write_provider, repo=op_repo
                )
                token_source = _GrantTokenSource()
                executor = PlaylistExecutor(
                    engine=engine,
                    settings=config,
                    provider=write_provider,
                    token_source=token_source,
                    planner=planner,
                    limiter=limiter,
                    repo=op_repo,
                    proposals=proposal_repo,
                )
                app.state.proposal_repo = proposal_repo
                app.state.operation_repo = op_repo
                app.state.playlist_reconciler = reconciler
                app.state.playlist_executor = executor
                app.state.playlist_proposal = PlaylistProposalService(
                    settings=config,
                    read_provider=provider,
                    write_provider=write_provider,
                    token_source=token_source,
                    planner=planner,
                    limiter=limiter,
                    repo=proposal_repo,
                    ranking=VideoRankingEngine(),
                )
                app.state.playlist_confirm = PlaylistConfirmService(
                    repo=proposal_repo,
                    executor=executor,
                    write_provider=write_provider,
                )
                yield
            finally:
                if retention_task is not None:
                    retention_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await retention_task
                engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_exception_handler(AppError, handle_app_error)
    app.add_middleware(
        AuthMiddleware, verifier=verifier or JwtVerifier.from_settings(config), config=config
    )
    app.add_middleware(OriginMiddleware, allowed=config.allowed_origins)
    app.add_middleware(RequestIDMiddleware)

    @app.middleware("http")
    async def hardening_middleware(
        request: Request, call_next: Callable[[Request], Any]
    ) -> Response:
        from starlette.responses import JSONResponse

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > 1_048_576:
                    return JSONResponse({"error": "Payload too large"}, status_code=413)
            except ValueError:
                return JSONResponse({"error": "Invalid Content-Length"}, status_code=400)
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.url.path.startswith(("/mcp", "/oauth/")):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {
            "status": "ok",
            "live_youtube": "enabled" if config.live_youtube_enabled else "disabled",
        }

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        log = logging.getLogger(__name__)
        live_status = "enabled" if config.live_youtube_enabled else "disabled"
        reasons: list[str] = []
        try:
            validate_settings(config)
            engine = getattr(app.state, "engine", None)
            runner = getattr(app.state, "retention_runner", None)
            if engine is None or runner is None:
                reasons.append("app_not_initialized")
            else:
                with session_scope(engine) as session:
                    session.execute(text("SELECT 1"))
                    mode = str(session.execute(text("PRAGMA journal_mode")).scalar() or "").lower()
                    if mode != "wal":
                        reasons.append(f"journal_mode={mode}")
                    tables = set(inspect(engine).get_table_names())
                    required = {"proposals", "operations", "deletion_requests", "retention_runs"}
                    missing = required - tables
                    if missing:
                        reasons.append("missing_tables")
                    now = datetime.now(UTC)
                    overdue = session.scalar(
                        select(func.count())
                        .select_from(DeletionRequestRecord)
                        .where(
                            and_(
                                DeletionRequestRecord.progress != "completed",
                                DeletionRequestRecord.deadline <= now,
                            )
                        )
                    )
                    if overdue and overdue > 0:
                        reasons.append("overdue_deletions")
                last_run = runner.last_completed_at()
                max_age = timedelta(seconds=config.retention_interval_seconds * 2 + 60)
                if last_run is None or (datetime.now(UTC) - last_run) > max_age:
                    reasons.append("retention_stale")
        except Exception as exc:
            reasons.append(f"exception:{type(exc).__name__}")

        if reasons:
            log.warning("Readiness degraded", extra={"reasons": reasons})
            return JSONResponse(
                {"status": "degraded", "live_youtube": live_status},
                status_code=503,
            )
        return JSONResponse({"status": "ok", "live_youtube": live_status}, status_code=200)

    app.state.google_link = google_link
    install_routes(app, config)
    app.mount("/", transport)
    return app
