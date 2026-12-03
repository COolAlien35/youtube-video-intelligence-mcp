"""Tests for RetentionRunner (5m/24h/7d/30d) and retention CLI."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import FakeClock, Principal
from yt_intel.config import Settings, get_settings
from yt_intel.operations.models import OperationState
from yt_intel.proposals.states import ProposalState
from yt_intel.retention import RetentionRunner
from yt_intel.retention.__main__ import main as retention_main
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import (
    ApprovalRecord,
    CacheEntryRecord,
    DeletionRequestRecord,
    GoogleGrantRecord,
    OperationRecord,
    PrincipalRecord,
    ProposalRecord,
    RetentionRunRecord,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        max_workflow_starts_per_minute=100,
    )


def test_retention_windows_with_injected_clock(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    engine = get_engine(settings)
    init_db(engine)
    t0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    clock = FakeClock(t0)
    principal = Principal("https://issuer.example", "alice")

    with session_scope(engine) as session:
        # 5m: proposed draft expiring at t0 + 5m, plus old expired approval handle
        session.add(
            ProposalRecord(
                proposal_id="prop_due",
                principal_key=principal.key,
                account_ref="sub_a",
                target_channel="UC_A",
                title="Due",
                description="",
                visibility="private",
                digest="d1",
                state=ProposalState.PROPOSED.value,
                expires_at=t0 + timedelta(minutes=5),
                created_at=t0,
            )
        )
        session.flush()
        session.add(
            ApprovalRecord(
                approval_id="app_old",
                proposal_id="prop_due",
                principal_key=principal.key,
                account_ref="sub_a",
                channel_id="UC_A",
                digest="d1",
                handle_hash="h1",
                expires_at=t0 + timedelta(minutes=5),
                created_at=t0,
            )
        )
        # 24h: non-terminal op at t0 + 0s and terminal proposal at t0 + 0s
        session.add(
            ProposalRecord(
                proposal_id="prop_term",
                principal_key=principal.key,
                account_ref="sub_a",
                target_channel="UC_A",
                title="Term",
                description="",
                visibility="private",
                digest="d2",
                state=ProposalState.COMPLETED.value,
                expires_at=t0 + timedelta(minutes=5),
                created_at=t0,
            )
        )
        session.flush()
        session.add(
            OperationRecord(
                operation_id="op_stale",
                principal_key=principal.key,
                proposal_id="prop_term",
                state=OperationState.CREATING.value,
                created_at=t0,
                updated_at=t0,
            )
        )
        # 7d: revoked grant + pending deletion request for bob
        bob = Principal("https://issuer.example", "bob")
        session.add(
            PrincipalRecord(
                principal_key=bob.key,
                issuer=bob.issuer,
                subject=bob.subject,
            )
        )
        session.flush()
        session.add(
            GoogleGrantRecord(
                principal_key=bob.key,
                account_ref="sub_b",
                granted_scopes="youtube.readonly",
                nonce=b"n",
                ciphertext=b"c",
                key_version=1,
                status="revoked",
                created_at=t0,
                updated_at=t0,
            )
        )
        session.add(
            DeletionRequestRecord(
                request_id="del_bob",
                principal_key=bob.key,
                requested_at=t0,
                deadline=t0 + timedelta(days=7),
                progress="pending",
            )
        )
        # 30d: cached YouTube API entry fetched at t0
        session.add(
            CacheEntryRecord(
                principal_key=principal.key,
                category="video",
                canonical_resource_id="SYNV_000001",
                fetched_at=t0,
                expires_at=t0 + timedelta(days=1),
                payload="{}",
            )
        )

    runner = RetentionRunner(engine, settings, clock=clock)

    # Just before 5m (299s): prop_due is NOT expired yet
    clock.advance(299)
    r_before_5m = runner.run_once()
    assert r_before_5m.expired_proposals == 0
    assert r_before_5m.completed_deletions == 1  # pending deletion processed on first pass

    # At 5m (300s): prop_due expires
    clock.advance(1)
    r_at_5m = runner.run_once()
    assert r_at_5m.expired_proposals == 1

    # At 24h (from t0): op_stale is marked FAILED (created/updated at t0)
    clock.advance(24 * 3600 - 300)
    r_24h = runner.run_once()
    assert r_24h.failed_stale_operations == 1

    # Cache entry still present before 30d
    clock.advance(28 * 86400 + 23 * 3600)
    r_before_30d = runner.run_once()
    assert r_before_30d.purged_cache_entries == 0

    # At 30d: cache entry is purged
    clock.advance(3600)
    r_at_30d = runner.run_once()
    assert r_at_30d.purged_cache_entries == 1
    engine.dispose()


def test_retention_runner_skips_when_locked(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    engine = get_engine(settings)
    init_db(engine)
    now = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    clock = FakeClock(now)
    with session_scope(engine) as session:
        session.add(
            RetentionRunRecord(
                run_id="ret_active",
                status="running",
                started_at=now - timedelta(seconds=10),
            )
        )
    report = RetentionRunner(engine, settings, clock=clock).run_once()
    assert report.skipped_locked is True
    engine.dispose()


def test_retention_runner_reclaims_stale_lock_and_purges_terminal_records(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    engine = get_engine(settings)
    init_db(engine)
    t0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    clock = FakeClock(t0)
    principal = Principal("https://issuer.example", "carol")

    with session_scope(engine) as session:
        session.add(
            PrincipalRecord(
                principal_key=principal.key,
                issuer=principal.issuer,
                subject=principal.subject,
            )
        )
        session.flush()
        # Stale lock older than 5 minutes should be reclaimed automatically.
        session.add(
            RetentionRunRecord(
                run_id="ret_stale",
                status="running",
                started_at=t0 - timedelta(minutes=6),
            )
        )
        # Terminal proposal & terminal operation older than 24h, plus revoked grant > 7d
        session.add(
            ProposalRecord(
                proposal_id="prop_done",
                principal_key=principal.key,
                account_ref="sub_c",
                target_channel="UC_C",
                title="Done",
                description="",
                visibility="private",
                digest="d_done",
                state=ProposalState.COMPLETED.value,
                expires_at=t0 - timedelta(days=2),
                created_at=t0 - timedelta(days=2),
            )
        )
        session.add(
            ProposalRecord(
                proposal_id="prop_unreferenced",
                principal_key=principal.key,
                account_ref="sub_c",
                target_channel="UC_C",
                title="Expired",
                description="",
                visibility="private",
                digest="d_exp",
                state=ProposalState.EXPIRED.value,
                expires_at=t0 - timedelta(days=2),
                created_at=t0 - timedelta(days=2),
            )
        )
        session.flush()
        session.add(
            OperationRecord(
                operation_id="op_done",
                principal_key=principal.key,
                proposal_id="prop_done",
                state=OperationState.COMPLETED.value,
                created_at=t0 - timedelta(days=2),
                updated_at=t0 - timedelta(days=2),
            )
        )
        session.add(
            GoogleGrantRecord(
                principal_key=principal.key,
                account_ref="sub_c",
                granted_scopes="youtube.readonly",
                nonce=b"n",
                ciphertext=b"c",
                key_version=1,
                status="revoked",
                created_at=t0 - timedelta(days=8),
                updated_at=t0 - timedelta(days=8),
            )
        )
        session.add(
            DeletionRequestRecord(
                request_id="del_overdue",
                principal_key="https://issuer.example|other",
                requested_at=t0 - timedelta(days=8),
                deadline=t0 - timedelta(hours=1),
                progress="in_progress",
            )
        )

    runner = RetentionRunner(engine, settings, clock=clock)
    assert runner.last_completed_at() is None
    report = runner.run_once()
    assert report.skipped_locked is False
    assert report.purged_terminal_operations == 1
    assert report.purged_terminal_proposals == 2
    assert report.purged_revoked_grants == 1
    assert report.overdue_deletions == 1
    assert runner.last_completed_at() == t0
    engine.dispose()


def test_retention_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        assert retention_main(["run-once"]) == 0
        ret_out = json.loads(capsys.readouterr().out)
        assert ret_out["skipped_locked"] is False
    finally:
        get_settings.cache_clear()
