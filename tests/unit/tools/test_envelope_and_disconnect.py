"""Unit tests for ToolEnvelope.unavailable and disconnect_google context guards."""

from __future__ import annotations

import pytest

from yt_intel.common import Principal, request_id_var
from yt_intel.tools.disconnect import disconnect_google
from yt_intel.tools.envelope import unavailable

pytestmark = pytest.mark.unit


def test_unavailable_requires_request_id_and_formats_error() -> None:
    with pytest.raises(RuntimeError, match="request context"):
        unavailable()

    token = request_id_var.set("req-test-123")
    try:
        env = unavailable()
        assert env.ok is False
        assert env.data is None
        assert env.request_id == "req-test-123"
        assert env.error is not None
        assert env.error["code"] == "NOT_IMPLEMENTED"
    finally:
        request_id_var.reset(token)


async def test_disconnect_google_requires_request_id() -> None:
    principal = Principal("https://issuer.example", "alice")
    with pytest.raises(RuntimeError, match="request context"):
        await disconnect_google("acct-1", principal=principal)
