"""Unit tests for server/app.py validation/middleware/readiness edges, guards, and request_id."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx2 as httpx
import pytest
from sqlalchemy import text
from tests.support.b_auth import FakeIssuer

from yt_intel.common.errors import AuthRequiredError
from yt_intel.config import Settings
from yt_intel.server.app import create_app
from yt_intel.server.auth import principal_var
from yt_intel.server.guards import get_principal
from yt_intel.server.request_id import RequestIDMiddleware

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.types import Receive, Scope, Send

pytestmark = pytest.mark.unit


def test_create_app_rejects_malformed_google_redirect_uri(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        google_redirect_uri="http://localhost:8000/wrong/path?foo=1",
    )
    with pytest.raises(ValueError, match="/oauth/google/callback"):
        create_app(settings, verifier=FakeIssuer().verifier())


async def test_middleware_rejects_non_numeric_content_length_and_readyz_catches_exceptions(
    tmp_path: Path,
) -> None:
    issuer = FakeIssuer()
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(settings, verifier=issuer.verifier())

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost:8000"
        ) as client,
    ):
        bad_len = await client.get("/healthz", headers={"Content-Length": "not-a-number"})
        assert bad_len.status_code == 400
        assert bad_len.json()["error"] == "Invalid Content-Length"

        # Drop a required table so /readyz detects missing_tables -> 503
        with app.state.engine.begin() as conn:
            conn.execute(text("DROP TABLE retention_runs"))
        missing_res = await client.get("/readyz")
        assert missing_res.status_code == 503
        assert missing_res.json()["status"] == "degraded"

        # Break engine execute path so /readyz catches unexpected exceptions -> 503
        app.state.engine = object()
        exc_res = await client.get("/readyz")
        assert exc_res.status_code == 503
        assert exc_res.json()["status"] == "degraded"


def test_get_principal_requires_active_principal() -> None:
    token = principal_var.set(None)
    try:
        with pytest.raises(AuthRequiredError):
            get_principal()
    finally:
        principal_var.reset(token)


async def test_request_id_middleware_reraises_error_after_response_started() -> None:
    async def _stream_then_fail(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("mid-stream failure")

    middleware = RequestIDMiddleware(_stream_then_fail)
    sent: list[dict[str, object]] = []

    async def _receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _send(message: dict[str, object]) -> None:
        sent.append(message)

    scope: Scope = {"type": "http", "method": "GET", "path": "/boom"}
    with pytest.raises(RuntimeError, match="mid-stream failure"):
        await middleware(scope, _receive, _send)  # type: ignore[arg-type]

    assert sent and sent[0]["status"] == 200
