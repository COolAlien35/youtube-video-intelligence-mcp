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
        "--cov-report=json:phase67-coverage.json`.",
        "Coverage CLI uses the existing locked pytest-cov dependency; persistent A-owned",
        "coverage configuration is still an owner handoff, not edited by C.",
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
        if parts[-1] in {"crypto.py", "executor.py", "reconciler.py", "constraints.py"}:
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
        "B's approval/state-machine implementation and A's retention/deletion/recovery",
        "modules are absent, so they contribute no executable lines to the denominator.",
        "That absence must never be reported as 100% coverage. Stub tool handlers can",
        "show 100% while still returning NOT_IMPLEMENTED. Their acceptance remains blocked.",
        "#117/#118/#126/#134/#141 prevent release signoff despite high measured coverage.",
        "",
        "Added tests cover malformed/unknown token keys, invalid nonce/ciphertext,",
        "empty-token rejection, nonfinite relevance, foreign executor snapshots/status",
        "and refusal to resume/reconcile terminal operations. Existing seeded constraints,",
        "fault matrix, quota concurrency and crypto AAD/tamper tests remain in the suite.",
        "",
        "No mandatory threshold was added without A's configuration review. An 80%",
        "overall target is a proposal, not a substitute for the literal demo/security gates.",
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
