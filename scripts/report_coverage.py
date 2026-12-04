"""Render package/critical-module branch coverage from a coverage.py JSON report."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def percentage(covered: int, total: int) -> str:
    return f"{100 * covered / total:.2f}%" if total else "n/a"


def row(name: str, summaries: list[dict[str, Any]]) -> str:
    lines = sum(item["covered_lines"] for item in summaries)
    statements = sum(item["num_statements"] for item in summaries)
    branches = sum(item["covered_branches"] for item in summaries)
    total_branches = sum(item["num_branches"] for item in summaries)
    return f"| {name} | {percentage(lines, statements)} | {percentage(branches, total_branches)} |"


def render(data: dict[str, Any], revision: str) -> str:
    total = data["totals"]
    lines = [
        "# Branch coverage report",
        "",
        f"Measured source revision: `{revision}`.",
        "Command: `uv run pytest --cov=yt_intel --cov-branch "
        "--cov-report=json:phase7-coverage.json`.",
        "Coverage CLI uses the locked `pytest-cov` dependency against the full offline suite.",
        "",
        "Overall coverage.py combined statement/branch percentage: "
        f"{total['percent_covered']:.2f}%.",
        "Statements and branches are also reported separately below, not conflated.",
        "",
        "| Area | Statement coverage | Branch coverage |",
        "|---|---|---|",
        row("All available yt_intel code", [total]),
    ]
    packages: dict[str, list[dict[str, Any]]] = defaultdict(list)
    critical = []
    for filename, entry in data["files"].items():
        parts = filename.replace("\\", "/").split("/")
        package = parts[parts.index("yt_intel") + 1] if "yt_intel" in parts else parts[-1]
        if package.endswith(".py"):
            package = "package root"
        packages[package].append(entry["summary"])
        if parts[-1] in {
            "crypto.py",
            "executor.py",
            "reconciler.py",
            "constraints.py",
            "runner.py",
            "recovery.py",
        }:
            critical.append(row("/".join(parts[-2:]), [entry["summary"]]))
    lines.extend(row(name, values) for name, values in sorted(packages.items()))
    lines += [
        "",
        "## Critical implemented modules",
        "",
        "| Module | Statement coverage | Branch coverage |",
        "|---|---|---|",
        *critical,
        "",
        "## Material limits and gaps",
        "",
        "Offline unit, contract, and protocol end-to-end suites cover core analytics,",
        "approval state machine, quota preflight/concurrency, `RetentionRunner`,",
        "startup recovery (`RecoveryScan`), and `/healthz` + `/readyz` readiness probes.",
        "",
        "Remaining uncovered branches are primarily:",
        "- `provider/account_live.py` and `provider/write_live.py`: live HTTP transport paths kept",
        "  gated while `YT_INTEL_LIVE_YOUTUBE_ENABLED=false` and",
        "  `YT_INTEL_PLAYLIST_WRITES_ENABLED=false` (`POL-01`..`POL-08` remain closed).",
        "- `account/loader.py`: additional Google Takeout CSV/JSON/HTML import branches.",
        "- Live Render deployment checks and manual MCP client (Claude Desktop) skill checks.",
        "",
        "Existing constraint, fault-matrix, quota-concurrency, crypto AAD/tamper, retention,",
        "and recovery tests remain in the suite.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    destination = ROOT / "docs/release/coverage.md"
    destination.write_text(
        render(json.loads(args.report.read_text(encoding="utf8")), args.revision), encoding="utf8"
    )
