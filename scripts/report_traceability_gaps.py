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
        "Phase 4-6 core implementation, contracts (#91), issue fixes (#147),",
        "and #126 Demo A-G e2e acceptance wiring (#148) are merged to main.",
        "Phase 7 RetentionRunner, RecoveryScan, /healthz, /readyz, ops runbook,",
        "and render.yaml alignment are delivered in PRs #151-#155.",
        "",
        "Remaining non-Verified items represent honest external or manual gates:",
        "- `POL-01`-`POL-08` (`Under Review`): live YouTube Data API v3 remains",
        "  disabled (`YT_INTEL_LIVE_YOUTUBE_ENABLED=false`,",
        "  `YT_INTEL_PLAYLIST_WRITES_ENABLED=false`) awaiting written determinations.",
        "- `SK-01`-`SK-05`, `TQ-7`-`TQ-8` (`Implemented`): scripted skill",
        "  validation and traces pass; manual Claude Desktop pass is pending.",
        "- `OPS-04`-`OPS-12` (`Implemented`): code, CLI, runbooks, and",
        "  `render.yaml` pass offline; live Render deployment verification is pending.",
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
