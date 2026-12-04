"""Unit tests for scripts.report_traceability_gaps and scripts.check_docs."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from scripts.check_docs import check_docs
from scripts.report_traceability_gaps import report

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_rtm_gap_report_matches_committed_file() -> None:
    generated = report(ROOT)
    committed = (ROOT / "docs/release/rtm_gap_report.md").read_text(encoding="utf8")
    assert generated == committed
    assert "Rows: 270." in generated
    assert "Strict structural errors: 0." in generated


def test_check_docs_passes_on_repo_and_flags_bad_env_and_links(tmp_path: Path) -> None:
    assert check_docs(ROOT) == []

    # Minimal synthetic repo tree exercising check_docs error branches
    fake_root = tmp_path / "doc_repo"
    for rel in (
        "src/yt_intel/tools/registry.py",
        "src/yt_intel/config/settings.py",
        "docs/index.md",
        "README.md",
    ):
        dest = fake_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)

    (fake_root / "README.md").write_text(
        "# Broken README\n\nUses `YT_INTEL_NOT_A_REAL_VAR` and [missing](docs/missing.md) TODO\n",
        encoding="utf8",
    )
    errors = check_docs(fake_root)
    assert any("YT_INTEL_NOT_A_REAL_VAR" in e for e in errors)
    assert any("missing.md" in e for e in errors)
    assert any("TODO" in e for e in errors)
