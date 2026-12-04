"""Edge-case unit tests for JwtVerifier, AuthMiddleware, and RequestIDMiddleware."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx2 as httpx
import pytest

from yt_intel.common.errors import InvalidTokenError
from yt_intel.config import Settings
from yt_intel.server.auth import AuthMiddleware, JwtVerifier
from yt_intel.server.request_id import RequestIDMiddleware

if TYPE_CHECKING:
    from starlette.types import Receive, Scope, Send

pytestmark = pytest.mark.unit


def test_jwt_verifier_from_settings_and_empty_config_fail_closed() -> None:
    v_empty = JwtVerifier("", "", lambda: {"keys": []})
    with pytest.raises(InvalidTokenError):
        v_empty.verify("header.payload.sig")

    v_no_url = JwtVerifier.from_settings(Settings(_env_file=None))
    with pytest.raises(InvalidTokenError):
        v_no_url._key("kid-1")


async def test_auth_and_request_id_middleware_handle_non_http_and_bad_schemes() -> None:
    seen_scopes: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen_scopes.append(scope["type"])
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

    cfg = Settings(_env_file=None)
    verifier = JwtVerifier("https://issuer.example", "authenticated", lambda: {"keys": []})
    app: Any = RequestIDMiddleware(AuthMiddleware(inner, verifier, cfg))

    # Non-HTTP scope (e.g. lifespan) passes straight through both middlewares
    async def noop_receive() -> dict[str, Any]:
        return {}

    async def noop_send(msg: dict[str, Any]) -> None:
        pass

    await app({"type": "lifespan"}, noop_receive, noop_send)
    assert seen_scopes == ["lifespan"]

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://localhost:8000"
    ) as c:
        bad_scheme = await c.get("/mcp", headers={"Authorization": "Basic dXNlcjpwYXNz"})
        assert bad_scheme.status_code == 401
        assert "www-authenticate" in {k.lower() for k in bad_scheme.headers}

        empty_bearer = await c.get("/mcp", headers={"Authorization": "Bearer "})
        assert empty_bearer.status_code == 401
