"""Edge-case unit tests for storage.db and ScopedSession."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from yt_intel.common import AppError, ErrorCode, Principal
from yt_intel.config import Settings
from yt_intel.storage import get_engine, init_db, scoped_select, session_scope
from yt_intel.storage.db import UTCDateTime
from yt_intel.storage.models import DailyQuotaRecord, DeletionRequestRecord
from yt_intel.storage.scoped import ScopedSession

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_utc_datetime_and_scoped_select_edges() -> None:
    dt_type = UTCDateTime()
    assert dt_type.process_bind_param(None, None) is None  # type: ignore[arg-type]
    assert dt_type.process_result_value(None, None) is None  # type: ignore[arg-type]

    naive = datetime(2026, 11, 1, 12, 0)
    bound = dt_type.process_bind_param(naive, None)  # type: ignore[arg-type]
    assert bound is not None and bound.tzinfo == UTC
    res = dt_type.process_result_value(naive, None)  # type: ignore[arg-type]
    assert res is not None and res.tzinfo == UTC

    with pytest.raises(ValueError, match="principal_key"):
        scoped_select(DailyQuotaRecord, "iss|alice")


def test_scoped_session_enforces_shared_models_and_ownership(tmp_path: Path) -> None:
    engine = get_engine(Settings(_env_file=None, data_dir=tmp_path / "data"))
    init_db(engine)
    alice = Principal("https://issuer.example", "alice")
    bob = Principal("https://issuer.example", "bob")

    with session_scope(engine) as session:
        with pytest.raises(AppError) as bad_principal:
            ScopedSession(session, "not-a-principal")  # type: ignore[arg-type]
        assert bad_principal.value.code == ErrorCode.FORBIDDEN

        scoped = ScopedSession(session, alice)
        assert scoped.raw_session is session

        # Shared DailyQuotaRecord is selectable without principal_key
        assert scoped.scalars(scoped.select(DailyQuotaRecord)) == []

        # Table without principal_key outside _SHARED_MODELS is rejected
        class _UnscopedModel:
            pass

        with pytest.raises(AppError) as unscoped_exc:
            scoped.select(_UnscopedModel)
        assert unscoped_exc.value.code == ErrorCode.FORBIDDEN

        # Empty principal_key on add() is populated from scoped principal
        req = DeletionRequestRecord(
            request_id="del_1",
            principal_key="",
            requested_at=datetime.now(UTC),
            deadline=datetime.now(UTC),
            progress="pending",
        )
        scoped.add(req)
        assert req.principal_key == alice.key
        scoped.flush()

        # Cross-tenant add and delete are forbidden
        bob_req = DeletionRequestRecord(
            request_id="del_2",
            principal_key=bob.key,
            requested_at=datetime.now(UTC),
            deadline=datetime.now(UTC),
            progress="pending",
        )
        with pytest.raises(AppError) as cross_add:
            scoped.add(bob_req)
        assert cross_add.value.code == ErrorCode.FORBIDDEN

        with pytest.raises(AppError) as cross_del:
            scoped.delete(bob_req)
        assert cross_del.value.code == ErrorCode.FORBIDDEN

        scoped.delete(req)
        assert scoped.scalar_one_or_none(scoped.select(DeletionRequestRecord)) is None
    engine.dispose()
