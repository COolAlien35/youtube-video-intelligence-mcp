"""Real MCP/OAuth harness using only synthetic account provider data.

The published FR-4 tool currently defaults to its legacy fixture loader. Hydrate
that provider with C's raw catalogue; do not replace authorization or metrics.
The shared-loader integration remains a separate owner acceptance gate.
"""

import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
from mcp.client import ClientSession
from mcp.client.streamable_http import streamable_http_client

from tests.support.fake_issuer import FakeIssuer
from yt_intel.config import Settings
from yt_intel.google_oauth.fake import FakeGoogleOAuth
from yt_intel.policy.ledger import ComplianceLedger
from yt_intel.provider import normalize
from yt_intel.provider.account import parse_playlist_items_response
from yt_intel.provider.fixture import FixtureProvider
from yt_intel.provider.models import PlaylistItem
from yt_intel.security.crypto import KeyRing
from yt_intel.server.app import create_app
from yt_intel.server.auth import JwtVerifier
from yt_intel.server.grant_binding import StoredGrants
from yt_intel.server.oauth_routes import GoogleLink
from yt_intel.storage import get_engine, init_db

ROOT = Path(__file__).resolve().parents[1] / "fixtures"
ORIGIN = "http://localhost:8000"
PERIOD = {"start": "2026-01-01", "end": "2026-01-02"}


def account_provider(sets):
    provider = FixtureProvider(ROOT / "youtube")
    for user, directory in sets.items():
        pages = {p.stem: json.loads(p.read_text()) for p in directory.glob("*.json")}
        for resource in ("likes", "subscriptions", "playlists"):
            provider.raw[f"user_{user}/{resource}"] = pages[resource]
        for raw in pages["likes"]["items"]:
            provider.videos[raw["id"]] = normalize.video(raw)
        for name, page in pages.items():
            if name.startswith("PLSYN_"):
                provider.items[f"user_{user}", name] = [
                    PlaylistItem(
                        item.playlist_item_id,
                        name,
                        item.video_id,
                        item.position,
                        item.playlist_item_added_at,
                    )
                    for item in parse_playlist_items_response(page).items
                ]
    return provider


@asynccontextmanager
async def account_app(tmp_path, *, sets=None, shared_loader_factory=None, **overrides):
    issuer = FakeIssuer()
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        google_redirect_uri=ORIGIN + "/oauth/google/callback",
        max_workflow_starts_per_minute=100,
        **overrides,
    )
    engine = get_engine(settings)
    init_db(engine)
    google = FakeGoogleOAuth(settings.google_redirect_uri)
    ledger = ComplianceLedger(engine)
    link = GoogleLink(
        google,
        KeyRing({1: secrets.token_bytes(32)}, active_version=1),
        StoredGrants(engine),
        lambda event, p: ledger.record(event, principal=p),
    )
    verifier = JwtVerifier(issuer.issuer, "FAKE_audience", lambda: issuer.jwks)
    shared_loader = shared_loader_factory(engine, settings) if shared_loader_factory else None
    app = create_app(settings, verifier=verifier, google_link=link, account_loader=shared_loader)

    async def call(user, name="engagement_analysis", args=None, *, require_envelope=True):
        async with (
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app),
                base_url=ORIGIN,
                headers={"Authorization": "Bearer " + issuer.mint(user)},
            ) as client,
            streamable_http_client(ORIGIN + "/mcp", http_client=client) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            result = await session.call_tool(name, args or {})
            if not require_envelope and result.structured_content is None:
                return {"protocol_error": True}
            assert result.structured_content is not None, result.content
            return result.structured_content

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as browser,
        ):
            provider = account_provider(
                sets
                or {
                    "alpha": ROOT / "account/set_a",
                    "beta": ROOT / "account/set_b",
                }
            )
            service = app.state.engagement
            service.provider = provider
            service.loader.provider = provider
            app.state.recommendations._provider = provider

            async def connect(user, *, scopes=None):
                response = await browser.get(
                    "/oauth/google/start",
                    headers={"Authorization": "Bearer " + issuer.mint(user)},
                )
                query = parse_qs(urlsplit(response.headers["location"]).query)
                kwargs = {} if scopes is None else {"scopes": scopes}
                code = google.authorize(query["code_challenge"][0], "user_" + user, **kwargs)
                return await browser.get(
                    "/oauth/google/callback",
                    params={"code": code, "state": query["state"][0]},
                )

            yield SimpleNamespace(
                app=app,
                call=call,
                connect=connect,
                browser=browser,
                issuer=issuer,
                provider=provider,
                service=service,
                engine=engine,
                settings=settings,
                google=google,
            )
    finally:
        engine.dispose()
