"""Edge-case unit tests for ISO 8601 duration parsing and untrusted text sanitization."""

from __future__ import annotations

import pytest

from yt_intel.common.durations import (
    DurationParseError,
    duration_seconds_or_none,
    parse_iso8601_duration,
)
from yt_intel.common.untrusted import sanitize_untrusted

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("bad", ["P", "PT", "P1DT", "PT1.5S", "-PT5S", "10M", 123])
def test_parse_iso8601_duration_rejects_invalid_inputs(bad: object) -> None:
    with pytest.raises(DurationParseError):
        parse_iso8601_duration(bad)  # type: ignore[arg-type]


def test_duration_seconds_or_none_handles_valid_and_invalid() -> None:
    assert duration_seconds_or_none(None) is None
    assert duration_seconds_or_none("PT0S") == 0
    assert duration_seconds_or_none("P1DT2H3M4S") == 86400 + 7200 + 180 + 4
    assert duration_seconds_or_none("not-a-duration") is None


def test_sanitize_untrusted_bounds_and_whitespace() -> None:
    with pytest.raises(ValueError, match="max_len"):
        sanitize_untrusted("hello", max_len=0)

    cleaned = sanitize_untrusted("Title\x00\u202e   \t   with\nlines    and spaces", max_len=15)
    assert "\x00" not in cleaned
    assert "\u202e" not in cleaned
    assert len(cleaned) <= 15
    assert cleaned.endswith("…")
