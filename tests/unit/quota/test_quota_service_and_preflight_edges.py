"""Unit tests for QuotaService type validation and QuotaPlanner/Reservation properties."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.quota import QuotaPlan, QuotaPlanner, QuotaService, batched_lookup_units
from yt_intel.storage import get_engine, init_db

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_quota_service_requires_settings_instance(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "quota"))
    init_db(engine)
    with pytest.raises(TypeError, match="Settings"):
        QuotaService(engine, "not-settings")  # type: ignore[arg-type]


def test_batched_lookup_units_and_reservation_properties(tmp_path: Path) -> None:
    assert batched_lookup_units(0) == 0
    assert batched_lookup_units(1) == 1
    assert batched_lookup_units(50) == 1
    assert batched_lookup_units(51) == 2

    with pytest.raises(ValueError, match="n_ids"):
        batched_lookup_units(-1)
    with pytest.raises(ValueError, match="batch"):
        batched_lookup_units(10, batch=0)

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "quota2",
        quota_common_daily_cap=10,
        quota_search_daily_cap=2,
    )
    engine = get_engine(settings)
    init_db(engine)
    service = QuotaService(engine, settings)
    planner = QuotaPlanner(service)
    principal = Principal("https://issuer.example", "alice")

    plan = QuotaPlan(common_units=4, search_calls=1)
    res = planner.reserve(principal, plan, workflow_id="wf-1")
    assert res.reservation_id
    assert res.plan == plan
    res.commit(QuotaPlan(common_units=2, search_calls=1))

    with pytest.raises(AppError) as exceeded:
        planner.reserve(principal, QuotaPlan(common_units=20, search_calls=0))
    assert exceeded.value.code is ErrorCode.QUOTA_EXCEEDED
