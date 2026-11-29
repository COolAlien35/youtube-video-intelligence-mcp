"""Phase 7 Person B security inventory, no-generic-proxy, write-path, and hardening tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

import httpx2
from mcp.server import MCPServer
from tests.support.mcp_client import mcp_client_app

from yt_intel.tools.registry import register_tools

if TYPE_CHECKING:
    from collections.abc import Iterable

_PUBLIC_PATHS = frozenset(
    {
        "/health",
        "/healthz",
        "/readyz",
        "/.well-known/oauth-protected-resource",
        "/privacy",
        "/data-deletion",
        "/oauth/google/callback",
        "/oauth/google/start",
        "/",
    }
)
_FORBIDDEN_PROXY_PARAMS = frozenset(
    {"url", "endpoint", "path", "method", "http_method", "passthrough"}
)


def _src_root() -> Path:
    return Path(__file__).resolve().parents[3] / "src" / "yt_intel"


def test_route_inventory_is_classified(tmp_path: Path) -> None:
    async def _check() -> None:
        async with mcp_client_app(tmp_path) as (app, _):
            route_paths = {getattr(route, "path", "") for route in app.routes}
            assert "/docs" not in route_paths
            assert "/redoc" not in route_paths
            assert "/openapi.json" not in route_paths
            for path in route_paths:
                if not path:
                    continue
                assert path in _PUBLIC_PATHS or path.startswith("/mcp"), (
                    f"Unclassified route: {path}"
                )

    asyncio.run(_check())


def test_write_calls_only_in_executor() -> None:
    root = _src_root()
    allowed_write_files = {
        root / "operations" / "executor.py",
        root / "provider" / "write.py",
        root / "provider" / "write_fixture.py",
        root / "provider" / "write_live.py",
    }
    for py_file in root.rglob("*.py"):
        if py_file in allowed_write_files:
            continue
        text = py_file.read_text(encoding="utf-8")
        assert ".create_playlist(" not in text, f"Unexpected create_playlist in {py_file}"
        assert ".insert_playlist_item(" not in text, f"Unexpected insert_playlist_item in {py_file}"


def test_no_generic_proxy_in_tool_schemas() -> None:
    server = MCPServer("proxy-check")
    register_tools(server)
    tools = asyncio.run(server.list_tools())
    for tool in tools:
        props: Iterable[str] = tool.input_schema.get("properties", {}).keys()
        bad = set(props) & _FORBIDDEN_PROXY_PARAMS
        assert not bad, f"Tool {tool.name} exposes forbidden proxy parameters: {bad}"


def test_hardening_headers_and_body_size_cap(tmp_path: Path) -> None:
    async def _check() -> None:
        async with (
            mcp_client_app(tmp_path) as (app, _),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app), base_url="http://localhost:8000"
            ) as client,
        ):
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.headers.get("x-content-type-options") == "nosniff"

            # Docs disabled
            assert (await client.get("/docs")).status_code in (401, 404)
            assert (await client.get("/openapi.json")).status_code in (401, 404)

            # Oversized Content-Length rejected with 413
            big = await client.post(
                "/mcp",
                headers={"Content-Length": str(2_000_000)},
                content=b"{}",
            )
            assert big.status_code == 413

            # Unauthenticated /mcp carries Cache-Control: no-store
            unauth = await client.post("/mcp", content=b"{}")
            assert unauth.status_code == 401
            assert unauth.headers.get("cache-control") == "no-store"

    asyncio.run(_check())
