"""Bounded exponential back-off retry for idempotent *read* operations (Phase 6).

Writes must NEVER be retried automatically; use this only for read calls
(``find_playlists``, ``list_playlist_items``, provider account lookups).
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import TYPE_CHECKING, TypeVar

from yt_intel.common.errors import AppError, ErrorCode

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

T = TypeVar("T")
logger = logging.getLogger(__name__)

# Only these codes are considered transient and eligible for retry.
_RETRYABLE_CODES: frozenset[ErrorCode] = frozenset(
    {ErrorCode.UPSTREAM_ERROR, ErrorCode.RATE_LIMITED}
)


async def retry_transient_read(
    fn: Callable[[], Awaitable[T]],
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 10.0,
    jitter: float = 0.5,
    sleep: Callable[[float], Awaitable[None]] | None = None,
    rng: random.Random | None = None,
) -> T:
    """Retry *fn* up to *attempts* times on transient :class:`AppError`.

    Non-transient ``AppError`` codes and all other exceptions are re-raised
    immediately without retrying.

    Args:
        fn: Zero-argument async callable to invoke (must be safe to call
            multiple times - i.e. a *read* operation).
        attempts: Maximum number of invocations (minimum 1).
        base_delay: Base sleep duration in seconds before the first retry.
        max_delay: Upper-bound cap on computed sleep duration (before jitter).
        jitter: Fractional jitter applied to the computed delay. A value of
            0.5 means +/-50 % of the delay is added uniformly at random.
        sleep: Async sleep callable; defaults to ``asyncio.sleep``. Inject a
            no-op in unit tests.
        rng: Random generator; a fresh instance is created when *None*.

    Returns:
        The return value of *fn* on its first successful invocation.

    Raises:
        AppError: The last transient error after all attempts are exhausted, or
            the first non-transient error immediately.
    """
    if attempts < 1:
        raise ValueError(f"attempts must be >= 1, got {attempts}")

    _sleep: Callable[[float], Awaitable[None]] = sleep or asyncio.sleep
    _rng: random.Random = rng or random.Random()  # noqa: S311
    last_exc: AppError | None = None

    for attempt in range(attempts):
        try:
            return await fn()  # type: ignore[return-value]
        except AppError as exc:
            if exc.code not in _RETRYABLE_CODES:
                raise
            last_exc = exc
            if attempt < attempts - 1:
                delay = min(base_delay * (2**attempt), max_delay)
                jitter_amount = _rng.uniform(-jitter, jitter) * delay
                sleep_time = max(0.0, delay + jitter_amount)
                logger.debug(
                    "retry_transient_read_sleeping",
                    extra={
                        "attempt": attempt + 1,
                        "attempts": attempts,
                        "sleep_seconds": round(sleep_time, 3),
                        "error_code": exc.code,
                    },
                )
                await _sleep(sleep_time)

    # All attempts exhausted - re-raise the last transient error.
    assert last_exc is not None
    raise last_exc
