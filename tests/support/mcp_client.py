"""Reusable Streamable HTTP MCP client harness for e2e and demo tests."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import httpx2
from mcp.client import ClientSession
from mcp.client.streamable_http import streamable_http_client

from tests.support.b_auth import FakeIssuer
from yt_intel.config import Settings
from yt_intel.server.app import create_app

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path


@asynccontextmanager
async def mcp_client_app(
    tmp_path: Path,
    *,
    settings_overrides: dict[str, Any] | None = None,
) -> AsyncIterator[tuple[Any, FakeIssuer]]:
    """Start the FastAPI/MCP app in-process and yield ``(app, issuer)``."""
    issuer = FakeIssuer()
    overrides = settings_overrides or {}
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        max_workflow_starts_per_minute=100,
        **overrides,
    )
    app = create_app(settings, verifier=issuer.verifier())
    async with app.router.lifespan_context(app):
        yield app, issuer


@asynccontextmanager
async def mcp_session(
    app: Any,
    issuer: FakeIssuer,
    *,
    subject: str = "alice",
    origin: str = "http://localhost:8000",
) -> AsyncIterator[ClientSession]:
    """Open an authenticated Streamable HTTP :class:`ClientSession` against *app*."""
    token = issuer.mint(subject=subject)
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app),
            base_url=origin,
            headers={"Authorization": f"Bearer {token}"},
        ) as client,
        streamable_http_client(f"{origin}/mcp", http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        yield session
