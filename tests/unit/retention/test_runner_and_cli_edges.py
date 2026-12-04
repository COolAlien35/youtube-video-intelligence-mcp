"""Unit tests for RetentionRunner error-isolation windows and retention/ops CLIs."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text

from yt_intel.config import Settings, get_settings
from yt_intel.ops import __main__ as ops_cli
from yt_intel.retention import __main__ as retention_cli
from yt_intel.retention.runner import RetentionRunner
from yt_intel.storage import get_engine, init_db

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_retention_runner_isolates_errors_per_window(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "ret_err")
    engine = get_engine(settings)
    init_db(engine)

    # Drop one table per retention window so every window isolates and logs its failure
    with engine.begin() as conn:
        for table in ("proposals", "operations", "deletion_requests", "cache_entries"):
            conn.execute(text(f"DROP TABLE {table}"))

    runner = RetentionRunner(engine, settings)
    report = runner.run_once()
    assert len(report.errors) == 4
    prefixes = {err.split(":", 1)[0] for err in report.errors}
    assert prefixes == {"5m_window", "24h_window", "7d_window", "30d_window"}
    assert runner.last_completed_at() is None


def test_retention_and_ops_cli_entrypoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("YT_INTEL_DATA_DIR", str(tmp_path / "cli_data"))
    get_settings.cache_clear()
    try:
        assert retention_cli.main(["run-once"]) == 0
        out_ret = json.loads(capsys.readouterr().out)
        assert out_ret["errors"] == []

        assert ops_cli.main(["quota-status"]) == 0
        out_quota = json.loads(capsys.readouterr().out)
        assert "common_used" in out_quota
        assert "search_cap" in out_quota
    finally:
        get_settings.cache_clear()
