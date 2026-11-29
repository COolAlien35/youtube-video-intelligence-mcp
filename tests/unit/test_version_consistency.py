"""Verify package version matches pyproject.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path

import yt_intel


def test_package_version_matches_pyproject() -> None:
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    assert yt_intel.__version__ == data["project"]["version"]
