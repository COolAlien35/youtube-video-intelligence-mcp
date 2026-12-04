"""Unit tests for unauthenticated /healthz and /readyz endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import httpx2 as httpx
import pytest
from sqlalchemy import delete
from tests.support.b_auth import FakeIssuer

from yt_intel.config import Settings
from yt_intel.server.app import create_app
from yt_intel.storage import session_scope
from yt_intel.storage.models import DeletionRequestRecord, RetentionRunRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        max_workflow_starts_per_minute=100,
    )


async def test_healthz_and_readyz_endpoints(tmp_path: Path) -> None:
    issuer = FakeIssuer()
    settings = _settings(tmp_path)
    app = create_app(settings, verifier=issuer.verifier())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost:8000"
        ) as c,
    ):
        hz = await c.get("/healthz")
        assert hz.status_code == 200
        assert hz.json() == {"status": "ok", "live_youtube": "disabled"}

        rz = await c.get("/readyz")
        assert rz.status_code == 200
        assert rz.json() == {"status": "ok", "live_youtube": "disabled"}

        # Overdue deletion degrades /readyz without leaking details in JSON body
        with session_scope(app.state.engine) as session:
            session.add(
                DeletionRequestRecord(
                    request_id=f"del_{uuid.uuid4().hex[:8]}",
                    principal_key="issuer|carol",
                    requested_at=datetime.now(UTC) - timedelta(days=8),
                    deadline=datetime.now(UTC) - timedelta(days=1),
                    progress="pending",
                )
            )
        degraded = await c.get("/readyz")
        assert degraded.status_code == 503
        assert degraded.json() == {"status": "degraded", "live_youtube": "disabled"}

        # Removing retention run history also degrades /readyz (retention_stale)
        with session_scope(app.state.engine) as session:
            session.execute(delete(DeletionRequestRecord))
            session.execute(delete(RetentionRunRecord))
        stale = await c.get("/readyz")
        assert stale.status_code == 503
        assert stale.json() == {"status": "degraded", "live_youtube": "disabled"}

        # Protected endpoints still require authentication
        mcp_resp = await c.post("/mcp", content=b"{}")
        assert mcp_resp.status_code == 401


async def test_readyz_degraded_before_lifespan_starts(tmp_path: Path) -> None:
    issuer = FakeIssuer()
    app = create_app(_settings(tmp_path), verifier=issuer.verifier())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://localhost:8000"
    ) as c:
        hz = await c.get("/healthz")
        assert hz.status_code == 200
        rz = await c.get("/readyz")
        assert rz.status_code == 503
        assert rz.json() == {"status": "degraded", "live_youtube": "disabled"}
