"""Unit tests for recommendations, similar_videos, profile, engagement, and analytics edges."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from tests.support.proposal_flow import ProposalFlowAdapter

from yt_intel.analytics.engine import distribution
from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.google_oauth.fake import FakeGoogleOAuth
from yt_intel.provider.account_models import Subscription
from yt_intel.ranking.engine import RankedItem
from yt_intel.security import KeyRing, encrypt_token
from yt_intel.server.oauth_routes import READ, GoogleLink
from yt_intel.services.engagement_fixture import require_connected_account
from yt_intel.services.profile import build_interest_profile
from yt_intel.services.recommendations import RecommendationService
from yt_intel.services.recommendations import _explain as rec_explain
from yt_intel.services.similar_videos import _explain as sv_explain
from yt_intel.storage import GrantRepo, ScopedSession, get_engine, init_db, session_scope
from yt_intel.storage.models import GoogleGrantRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_explanations_distribution_and_subscription_profile_edges() -> None:
    with pytest.raises(ValueError, match="limit"):
        distribution([("a", "A")], limit=0)

    zero_item = RankedItem(id="v1", score=0.0, factors={}, top_terms=())
    assert sv_explain(zero_item) == "No matching metadata signals in this candidate pool."
    assert rec_explain(zero_item, subscribed=True).endswith("From a channel you subscribe to.")

    profile = build_interest_profile(
        liked_videos=[],
        subscriptions=[
            Subscription(  # type: ignore[list-item]
                subscription_id="sub-1",
                channel_id="UC0000000000000000000001",
                channel_title="Linear Algebra Studio",
                subscription_created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        ],
        playlists=[],
    )
    assert profile.usable is True
    assert "linear" in profile.term_counts
    assert profile.term_sources["linear"] == ("subscriptions",)


async def test_require_connected_account_and_recommendations_edges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "rec_edge")
    engine = get_engine(settings)
    init_db(engine)
    principal = Principal("https://issuer.example", "alice")
    ring = KeyRing({1: b"\x11" * 32}, active_version=1)
    blob = encrypt_token("refresh-tok", principal=principal, keyring=ring)

    with session_scope(engine) as session:
        GrantRepo(ScopedSession(session, principal)).save(
            principal,
            account_ref="user_alice",
            scopes=[READ],
            blob=blob,
        )

    # Non-fake Google client triggers POLICY_GATE_CLOSED
    fake_oauth = FakeGoogleOAuth("http://localhost:8000/oauth/google/callback")
    fake_link = GoogleLink(fake_oauth, ring, object(), lambda *_: None)
    non_fake_link = GoogleLink(SimpleNamespace(), ring, object(), lambda *_: None)  # type: ignore[arg-type]
    with pytest.raises(AppError) as gate_err:
        await require_connected_account(engine, non_fake_link, principal)
    assert gate_err.value.code is ErrorCode.POLICY_GATE_CLOSED

    # Corrupt stored grant ciphertext fields -> AUTH_EXPIRED_OR_REVOKED (invalid_grant)
    with session_scope(engine) as session:
        row = ScopedSession(session, principal).scalar_one_or_none(
            ScopedSession(session, principal).select(GoogleGrantRecord)
        )
        assert row is not None
        row.ciphertext = b""
    with pytest.raises(AppError) as empty_cipher:
        await require_connected_account(engine, fake_link, principal)
    assert empty_cipher.value.code is ErrorCode.AUTH_EXPIRED_OR_REVOKED
    assert empty_cipher.value.details["reason"] == "invalid_grant"

    # Subject mismatch -> AUTH_EXPIRED_OR_REVOKED (insufficient_scope)
    with session_scope(engine) as session:
        row = ScopedSession(session, principal).scalar_one_or_none(
            ScopedSession(session, principal).select(GoogleGrantRecord)
        )
        assert row is not None
        row.nonce = blob.nonce
        row.ciphertext = blob.ciphertext
        row.key_version = blob.key_version
        row.account_ref = "wrong_subject"

    async def _async_tokens() -> SimpleNamespace:
        return SimpleNamespace(access_token="at", scopes={READ})  # noqa: S106

    async def _async_subject() -> str:
        return "actual_subject"

    monkeypatch.setattr(fake_link.google, "refresh", lambda _r: _async_tokens())
    monkeypatch.setattr(fake_link.google, "subject", lambda _a: _async_subject())

    with pytest.raises(AppError) as scope_err:
        await require_connected_account(engine, fake_link, principal)
    assert scope_err.value.code is ErrorCode.AUTH_EXPIRED_OR_REVOKED
    assert scope_err.value.details["reason"] == "insufficient_scope"


async def test_recommendations_max_results_and_empty_candidates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = ProposalFlowAdapter(tmp_path)
    try:
        await adapter.ensure_connected(adapter.principal.subject)
        rec = RecommendationService(
            adapter.engine,
            adapter.link,
            adapter.read_provider,
            adapter.planner,
            adapter.limiter,
            adapter.settings,
        )
        with pytest.raises(AppError) as bad_max:
            await rec.run(adapter.principal, max_results=0)
        assert bad_max.value.code is ErrorCode.INVALID_INPUT

        async def _empty_gather(*_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(videos={}, common_units=1, search_calls=1)

        monkeypatch.setattr(
            "yt_intel.services.recommendations.gather_video_candidates", _empty_gather
        )
        result = await rec.run(adapter.principal, max_results=3)
        assert result.insufficient_data is True
        assert result.insufficient_data_reason == "no_candidates_found"
    finally:
        adapter.close()
