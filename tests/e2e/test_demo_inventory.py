"""Inventory only: presence/markers/traceability is not a release pass."""

import ast
import csv
import re
from pathlib import Path


def test_exactly_seven_canonical_demos_have_markers_and_rtm_evidence():
    root = Path(__file__).resolve().parents[2]
    paths = sorted((root / "tests/e2e").glob("test_demo_[a-g]_*.py"))
    assert len(paths) == 7
    assert [re.fullmatch(r"test_demo_([a-g])_.+\.py", path.name)[1] for path in paths] == list(
        "abcdefg"
    )
    with (root / "docs/rtm/requirements_rtm.csv").open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    notes = " ".join(row["notes"] for row in rows)
    demo_map = (root / "docs/demos.md").read_text(encoding="utf8")
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf8"))
        markers = [
            node
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "pytestmark"
                for target in node.targets
            )
        ]
        assert markers and any(
            isinstance(node, ast.Attribute) and node.attr == "demo" for node in ast.walk(markers[0])
        )
        assert path.name in notes and path.name in demo_map
