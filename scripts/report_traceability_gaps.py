"""Run with python -m scripts.report_traceability_gaps to rebuild the gap report."""

import csv
from collections import Counter
from pathlib import Path

from scripts.validate_traceability import validate

ROOT = Path(__file__).resolve().parents[1]


def report(root: Path = ROOT) -> str:
    path = root / "docs/rtm/requirements_rtm.csv"
    errors = validate(path, strict=True)
    with path.open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    counts = Counter(row["status"] for row in rows)
    lines = [
        "# RTM gap report — Person C Phase 7",
        "",
        "Structural validation and acceptance are separate gates. A valid TQ reference",
        "does not prove that its behavior has been implemented or verified.",
        "",
        f"Rows: {len(rows)}. Status counts: {dict(sorted(counts.items()))}.",
        f"Strict structural errors: {len(errors)}.",
        "",
        *[f"- {error}" for error in errors],
        "## Current project dependencies",
        "",
        "All C Phase 4/5 PRs #108-#120 are merged to main. #117 remains open",
        "for shared-loader authorization/coverage; #118 blocks FR-3 acceptance.",
        "B's proposal/approval services and real MCP write harness are absent.",
        "A's write aggregate #121 and D's contracts #91 need paired review/main merge.",
        "Retention/deletion/recovery implementation is not yet published by A.",
        "",
        "C can implement pure constraints, fixtures, network isolation, ranking",
        "evaluation and evidence tooling now. Playlist e2e tests and release signoff",
        "must remain blocked until their real dependencies exist.",
        "",
        "A requested configuration: demo/slow/benchmark/regression markers with",
        "strict markers and branch coverage (coordination issue #126).",
        "",
        "## Evidence/status gaps by existing requirement",
        "",
        "Owner is the recorded RTM owner; TBD requires team allocation, not an",
        "invented assignment. D proposes Verified changes after C reviews evidence.",
        "",
        "| Requirement | Recorded owner | Status | Remaining gate |",
        "|---|---|---|---|",
    ]
    for row in rows:
        if row["status"] != "Verified":
            reason = (
                "Independent acceptance/signoff pending"
                if row["status"] == "Implemented"
                else "Implementation/evidence and independent acceptance pending"
            )
            if row["owner"] == "TBD":
                reason += "; owner allocation required"
            lines.append(f"| {row['req_id']} | {row['owner']} | {row['status']} | {reason} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    destination = ROOT / "docs/release/rtm_gap_report.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(report(), encoding="utf8")
