"""Guardrails ensuring render.yaml stays aligned with ops runbooks and fail-closed defaults."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _render_env_value(text: str, key: str) -> str | None:
    pattern = rf"-\s+key:\s+{re.escape(key)}\s*\n\s+value:\s+([^\r\n#]+)"
    match = re.search(pattern, text)
    if match is None:
        return None
    return match.group(1).strip().strip('"').strip("'")


def test_render_yaml_matches_ops_runbook_and_policy_defaults() -> None:
    text = (_REPO_ROOT / "render.yaml").read_text(encoding="utf-8")

    health_match = re.search(r"^\s*healthCheckPath:\s*(\S+)", text, re.MULTILINE)
    assert health_match is not None
    assert health_match.group(1) == "/readyz"

    assert re.search(r"^    plan: starter$", text, re.MULTILINE)
    assert re.search(r"^    region: singapore$", text, re.MULTILINE)
    assert re.search(r"^    numInstances: 1$", text, re.MULTILINE)
    assert re.search(
        r"^    disk:\n      name: \S+\n      mountPath: /var/data$", text, re.MULTILINE
    )
    assert re.search(r"^    startCommand: .* --workers 1(?: |$)", text, re.MULTILINE)

    assert _render_env_value(text, "YT_INTEL_ENVIRONMENT") == "prod"
    assert _render_env_value(text, "YT_INTEL_DATA_DIR") == "/var/data"
    assert _render_env_value(text, "YT_INTEL_REQUIRE_HTTPS") == "true"
    assert _render_env_value(text, "YT_INTEL_TRUST_PROXY_HEADERS") == "true"
    assert _render_env_value(text, "YT_INTEL_LIVE_YOUTUBE_ENABLED") == "false"
    assert _render_env_value(text, "YT_INTEL_PLAYLIST_WRITES_ENABLED") == "false"
    for gate in range(1, 9):
        assert _render_env_value(text, f"YT_INTEL_POL_{gate:02}_OPEN") == "false"


def test_render_fixture_demo_uses_free_compute_and_closes_live_features() -> None:
    text = (_REPO_ROOT / "render-demo.yaml").read_text(encoding="utf-8")

    assert re.search(r"^    plan: free$", text, re.MULTILINE)
    assert re.search(r"^    healthCheckPath: /readyz$", text, re.MULTILINE)
    assert not re.search(r"^\s*(disk|databases):", text, re.MULTILINE)
    assert 'YT_INTEL_FIXTURE_DEMO_ORIGIN="${RENDER_EXTERNAL_URL:?}"' in text
    assert _render_env_value(text, "YT_INTEL_ENVIRONMENT") == "prod"
    assert _render_env_value(text, "YT_INTEL_LIVE_YOUTUBE_ENABLED") == "false"
    assert _render_env_value(text, "YT_INTEL_PLAYLIST_WRITES_ENABLED") == "false"
