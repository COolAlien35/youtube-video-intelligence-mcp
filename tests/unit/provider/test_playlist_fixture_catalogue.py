from pathlib import Path

import pytest
from tests.support.playlist_fixture_builder import build, catalogue

pytestmark = pytest.mark.regression


def test_committed_playlist_cases_are_reproducible_and_synthetic(tmp_path):
    build(tmp_path)
    committed = Path(__file__).resolve().parents[2] / "fixtures/playlists"
    for generated in tmp_path.glob("*.json"):
        # Git may check out CRLF on Windows; fixture content must be reproducible
        # across checkout settings, rather than tied to platform newline bytes.
        assert generated.read_text(encoding="utf8") == (committed / generated.name).read_text(
            encoding="utf8"
        )
        assert "@" not in generated.read_text() and "https://" not in generated.read_text()
    data = catalogue()
    candidates = data["candidates"]
    assert sum(item["duration_seconds"] for item in candidates[:6]) == 7200
    assert {1200, 1201, None} <= {item["duration_seconds"] for item in candidates}
    assert {None, "und", "en", "en-US", "fr"} <= {item["language"] for item in candidates}
    assert all(item["video_id"].startswith("SYNV_") for item in candidates)
    assert len({item["video_id"] for item in candidates}) < len(candidates)
    assert len(data["lookalikes"]) == 2
