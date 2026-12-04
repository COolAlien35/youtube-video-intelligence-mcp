"""Unit tests for tool handler request-context guards and delete_data fallback branches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal, request_id_var
from yt_intel.config import Settings
from yt_intel.proposals import ProposalRepo
from yt_intel.security import KeyRing, encrypt_token
from yt_intel.server.auth import application_state
from yt_intel.storage import GrantRepo, ScopedSession, get_engine, init_db, session_scope
from yt_intel.tools.confirm_execute_playlist import confirm_execute_playlist
from yt_intel.tools.delete_data import delete_data
from yt_intel.tools.engagement_analysis import Period, engagement_analysis
from yt_intel.tools.operation_status import operation_status
from yt_intel.tools.propose_playlist import propose_playlist
from yt_intel.tools.recommendations import recommendations
from yt_intel.tools.similar_channels import similar_channels
from yt_intel.tools.similar_videos import similar_videos

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


@dataclass
class _StubAppState:
    proposal_repo: ProposalRepo
    google_oauth: object | None = None
    keyring: KeyRing | None = None
    oauth_states: object | None = None
    grant_repo: object | None = None
    cache_invalidation_hook: object | None = None
    oauth_config: object | None = None


async def test_all_tool_handlers_require_request_context() -> None:
    principal = Principal("https://issuer.example", "alice")

    with pytest.raises(RuntimeError, match="request context"):
        await confirm_execute_playlist("prop-1", principal=principal)
    with pytest.raises(RuntimeError, match="request context"):
        await delete_data(confirm=True, principal=principal)
    with pytest.raises(RuntimeError, match="request context"):
        await engagement_analysis(
            "liked_videos",
            Period(start="2026-01-01", end="2026-01-02"),
            principal=principal,
        )
    with pytest.raises(RuntimeError, match="request context"):
        await operation_status("op-1", principal=principal)
    with pytest.raises(RuntimeError, match="request context"):
        await propose_playlist("python", 300, principal=principal)
    with pytest.raises(RuntimeError, match="request context"):
        await recommendations(principal=principal)
    with pytest.raises(RuntimeError, match="request context"):
        await similar_channels("UC_TEST", principal=principal)
    with pytest.raises(RuntimeError, match="request context"):
        await similar_videos("dQw4w9WgXcQ", principal=principal)


async def test_delete_data_handles_unconfigured_oauth_and_disconnect_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "delete_fallback"))
    init_db(engine)
    principal = Principal("https://issuer.example", "alice")
    proposal_repo = ProposalRepo(engine)

    # Case 1: get_link(state) raises AppError (no OAuth configured on state) -> still purges
    stub_state = _StubAppState(proposal_repo=proposal_repo)
    state_token = application_state.set(stub_state)  # type: ignore[arg-type]
    rid_token = request_id_var.set("req-delete-1")
    try:
        res1 = await delete_data(confirm=True, principal=principal)
    finally:
        request_id_var.reset(rid_token)
        application_state.reset(state_token)

    assert res1.ok is True
    assert res1.data is not None
    assert res1.data.revoked_accounts == 0

    # Case 2: grant exists, link.disconnect raises AppError -> swallowed and counted as 0 revoked
    ring = KeyRing({1: bytes([0x11]) * 32}, active_version=1)
    blob = encrypt_token("refresh-a-1", principal=principal, keyring=ring)
    with session_scope(engine) as session:
        GrantRepo(ScopedSession(session, principal)).save(
            principal,
            account_ref="acct-1",
            scopes=["https://www.googleapis.com/auth/youtube.readonly"],
            blob=blob,
        )

    class _FailingDisconnect:
        async def disconnect(self, p: Principal, ref: str) -> None:
            raise AppError(ErrorCode.INTERNAL_ERROR, "revocation failed")

    full_state = _StubAppState(proposal_repo=proposal_repo, keyring=ring)
    monkeypatch.setattr("yt_intel.tools.delete_data.get_link", lambda _s: _FailingDisconnect())

    state_token = application_state.set(full_state)  # type: ignore[arg-type]
    rid_token = request_id_var.set("req-delete-2")
    try:
        res2 = await delete_data(confirm=True, principal=principal)
    finally:
        request_id_var.reset(rid_token)
        application_state.reset(state_token)

    assert res2.ok is True
    assert res2.data is not None
    assert res2.data.revoked_accounts == 0
