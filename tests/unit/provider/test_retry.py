"""Unit tests for retry_transient_read (Phase 6)."""

from __future__ import annotations

import pytest

from yt_intel.common.errors import AppError, ErrorCode
from yt_intel.provider.retry import retry_transient_read


async def _noop_sleep(_: float) -> None:
    pass


def _make_counter_fn(values: list[object]) -> object:
    """Return an async callable that yields successive values/exceptions."""
    idx = [0]

    async def _fn() -> object:
        v = values[idx[0]]
        idx[0] += 1
        if isinstance(v, Exception):
            raise v
        return v

    return _fn


async def test_retry_succeeds_on_third_attempt() -> None:
    transient = AppError(ErrorCode.UPSTREAM_ERROR, "upstream", retryable=True)
    fn = _make_counter_fn([transient, transient, "ok"])
    result = await retry_transient_read(fn, attempts=3, sleep=_noop_sleep)  # type: ignore[arg-type]
    assert result == "ok"


async def test_retry_does_not_retry_non_transient_errors() -> None:
    permanent = AppError(ErrorCode.INVALID_INPUT, "bad input")
    fn = _make_counter_fn([permanent])
    with pytest.raises(AppError) as exc_info:
        await retry_transient_read(fn, attempts=3, sleep=_noop_sleep)  # type: ignore[arg-type]
    assert exc_info.value.code == ErrorCode.INVALID_INPUT


async def test_retry_raises_after_all_attempts_exhausted() -> None:
    transient = AppError(ErrorCode.RATE_LIMITED, "rate limited", retryable=True)
    fn = _make_counter_fn([transient, transient, transient])
    with pytest.raises(AppError) as exc_info:
        await retry_transient_read(fn, attempts=3, sleep=_noop_sleep)  # type: ignore[arg-type]
    assert exc_info.value.code == ErrorCode.RATE_LIMITED


async def test_retry_first_attempt_success_no_sleep() -> None:
    sleep_called: list[float] = []

    async def _sleep(s: float) -> None:
        sleep_called.append(s)

    fn = _make_counter_fn(["first_ok"])
    result = await retry_transient_read(fn, attempts=3, sleep=_sleep)  # type: ignore[arg-type]
    assert result == "first_ok"
    assert sleep_called == []


async def test_retry_non_app_error_propagates_immediately() -> None:
    async def _raise_value_error() -> None:
        raise ValueError("unexpected")

    with pytest.raises(ValueError, match="unexpected"):
        await retry_transient_read(_raise_value_error, attempts=3, sleep=_noop_sleep)


async def test_retry_invalid_attempts_raises_value_error() -> None:
    async def _fn() -> str:
        return "x"

    with pytest.raises(ValueError):
        await retry_transient_read(_fn, attempts=0)
