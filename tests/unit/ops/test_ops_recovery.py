"""Tests for RecoveryScan and operational CLI (`python -m yt_intel.ops`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import select

from yt_intel.common import FakeClock, Principal
from yt_intel.config import Settings, get_settings
from yt_intel.operations.models import ItemOutcome, OperationState
from yt_intel.ops import RecoveryScan
from yt_intel.ops.__main__ import main as ops_main
from yt_intel.proposals.states import ProposalState
from yt_intel.storage import get_engine, init_db, session_scope
from yt_intel.storage.models import OperationItemRecord, OperationRecord, ProposalRecord

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        max_workflow_starts_per_minute=100,
    )


def test_recovery_scan_marks_interrupted_writes_uncertain(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    engine = get_engine(settings)
    init_db(engine)
    now = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    clock = FakeClock(now)
    principal = Principal("https://issuer.example", "alice")

    with session_scope(engine) as session:
        session.add(
            ProposalRecord(
                proposal_id="prop_1",
                principal_key=principal.key,
                account_ref="sub_a",
                target_channel="UC_A",
                title="Test",
                description="",
                visibility="private",
                digest="d1",
                state=ProposalState.APPROVED.value,
                expires_at=now - timedelta(seconds=1),
                created_at=now - timedelta(minutes=6),
            )
        )
        session.flush()
        session.add(
            OperationRecord(
                operation_id="op_1",
                principal_key=principal.key,
                proposal_id="prop_1",
                state=OperationState.CREATING.value,
                created_at=now,
                updated_at=now,
            )
        )
        session.flush()
        session.add(
            OperationItemRecord(
                principal_key=principal.key,
                operation_id="op_1",
                position=0,
                video_id="SYNV_000001",
                outcome=ItemOutcome.INSERTING.value,
            )
        )

    report = RecoveryScan(engine, clock=clock).run()
    assert report.uncertain_operations == 1
    assert report.uncertain_items == 1
    assert report.expired_proposals == 1

    with session_scope(engine) as session:
        op = session.scalar(select(OperationRecord).where(OperationRecord.operation_id == "op_1"))
        item = session.scalar(
            select(OperationItemRecord).where(OperationItemRecord.operation_id == "op_1")
        )
        assert op is not None and op.state == OperationState.OUTCOME_UNCERTAIN.value
        assert item is not None and item.outcome == ItemOutcome.UNCERTAIN.value
    engine.dispose()


def test_recovery_scan_leaves_completed_operations_untouched(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    engine = get_engine(settings)
    init_db(engine)
    now = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    clock = FakeClock(now)
    principal = Principal("https://issuer.example", "bob")

    with session_scope(engine) as session:
        session.add(
            ProposalRecord(
                proposal_id="prop_done",
                principal_key=principal.key,
                account_ref="sub_b",
                target_channel="UC_B",
                title="Completed",
                description="",
                visibility="private",
                digest="d_done",
                state=ProposalState.COMPLETED.value,
                expires_at=now + timedelta(minutes=5),
                created_at=now,
            )
        )
        session.flush()
        session.add(
            OperationRecord(
                operation_id="op_done",
                principal_key=principal.key,
                proposal_id="prop_done",
                state=OperationState.COMPLETED.value,
                created_at=now,
                updated_at=now,
            )
        )
        session.flush()
        session.add(
            OperationItemRecord(
                principal_key=principal.key,
                operation_id="op_done",
                position=0,
                video_id="SYNV_000002",
                outcome=ItemOutcome.INSERTED.value,
            )
        )

    report = RecoveryScan(engine, clock=clock).run()
    assert report.uncertain_operations == 0
    assert report.uncertain_items == 0
    assert report.expired_proposals == 0

    with session_scope(engine) as session:
        op = session.scalar(
            select(OperationRecord).where(OperationRecord.operation_id == "op_done")
        )
        item = session.scalar(
            select(OperationItemRecord).where(OperationItemRecord.operation_id == "op_done")
        )
        assert op is not None and op.state == OperationState.COMPLETED.value
        assert item is not None and item.outcome == ItemOutcome.INSERTED.value
    engine.dispose()


def test_ops_cli_integrity_quota_and_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        assert ops_main(["integrity-check"]) == 0
        int_out = json.loads(capsys.readouterr().out)
        assert int_out["status"] == "ok"
        assert int_out["journal_mode"].lower() == "wal"

        assert ops_main(["quota-status"]) == 0
        q_out = json.loads(capsys.readouterr().out)
        assert q_out["common_used"] == 0

        backup_file = tmp_path / "backups" / "copy.db"
        assert ops_main(["backup", str(backup_file)]) == 0
        b_out = json.loads(capsys.readouterr().out)
        assert b_out["status"] == "ok"
        assert backup_file.is_file()
    finally:
        get_settings.cache_clear()


def test_ops_backup_rejects_non_sqlite_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("YT_INTEL_DATABASE_URL", "postgresql://user:pass@localhost/yt_intel")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="SQLite"):
            ops_main(["backup", str(tmp_path / "out.db")])
    finally:
        get_settings.cache_clear()
