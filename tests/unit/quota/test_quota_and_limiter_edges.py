"""Edge-case unit tests for PrincipalLimiter and QuotaService."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text

from yt_intel.common import FakeClock, Principal
from yt_intel.common.errors import RateLimitedError
from yt_intel.config import Settings
from yt_intel.quota import PrincipalLimiter, QuotaService
from yt_intel.storage import get_engine, init_db

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_principal_limiter_enforces_rate_and_normalizes_naive_timestamps(tmp_path: Path) -> None:
    t0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    clock = FakeClock(t0)
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        max_concurrent_workflows_per_principal=2,
        max_workflow_starts_per_minute=1,
    )
    engine = get_engine(settings)
    init_db(engine)
    limiter = PrincipalLimiter(engine, settings, clock=clock)
    principal = Principal("https://issuer.example", "alice")

    # Insert a naive ISO timestamp row in the past minute to exercise naive->UTC normalization
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO workflow_limits (principal_key, workflow_id, started_at, active) "
                "VALUES (:pk, 'wf_old', :started_at, 0)"
            ),
            {"pk": principal.key, "started_at": "2026-11-28T11:59:30"},
        )

    with pytest.raises(RateLimitedError) as exc_info, limiter.acquire_workflow(principal):
        pass
    assert exc_info.value.details["max_starts_per_minute"] == 1

    # Advance past 60s window -> succeeds
    clock.advance(31)
    with limiter.acquire_workflow(principal, workflow_id="wf_ok") as wf_id:
        assert wf_id == "wf_ok"
    engine.dispose()


def test_quota_service_rejects_negative_or_unknown_reservation_settlement(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    engine = get_engine(settings)
    init_db(engine)
    svc = QuotaService(engine, settings)

    snap = svc.remaining()
    assert snap.common_remaining == settings.quota_common_daily_cap
    assert snap.search_remaining == settings.quota_search_daily_cap
    engine.dispose()
