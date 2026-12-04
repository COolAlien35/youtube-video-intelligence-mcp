"""Unit tests for GoogleWebClient using httpx.MockTransport (no network)."""

from __future__ import annotations

import httpx
import pytest

from yt_intel.common import AppError, ErrorCode
from yt_intel.common.errors import ReauthorizationRequiredError
from yt_intel.google_oauth.client import GoogleWebClient

pytestmark = pytest.mark.unit


async def test_google_web_client_subject_and_revoke_success_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/userinfo":
            auth = request.headers.get("Authorization", "")
            if auth == "Bearer good":
                return httpx.Response(200, json={"sub": "google-sub-123"})
            if auth == "Bearer empty-sub":
                return httpx.Response(200, json={"sub": "  "})
            return httpx.Response(401, json={"error": "unauthorized"})
        if request.url.path == "/revoke":
            body = request.content.decode("utf-8")
            if "good-refresh" in body:
                return httpx.Response(200, json={})
            return httpx.Response(503, json={"error": "unavailable"})
        if request.url.path == "/token":
            body = request.content.decode("utf-8")
            if "bad-shape" in body:
                return httpx.Response(200, json={"access_token": "", "scope": 123})
            return httpx.Response(500, json={"error": "server_error"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GoogleWebClient("cid", "FAKE_secret", "https://app.example/cb", http)

        assert await client.subject("good") == "google-sub-123"
        with pytest.raises(ReauthorizationRequiredError):
            await client.subject("empty-sub")
        with pytest.raises(ReauthorizationRequiredError):
            await client.subject("bad")

        await client.revoke("good-refresh")
        with pytest.raises(AppError) as revoke_exc:
            await client.revoke("bad-refresh")
        assert revoke_exc.value.code == ErrorCode.UPSTREAM_ERROR

        with pytest.raises(AppError) as tok_exc:
            await client.exchange_code("bad-shape", "verifier")
        assert tok_exc.value.code == ErrorCode.UPSTREAM_ERROR

        with pytest.raises(AppError) as refresh_exc:
            await client.refresh("server-err")
        assert refresh_exc.value.code == ErrorCode.UPSTREAM_ERROR
