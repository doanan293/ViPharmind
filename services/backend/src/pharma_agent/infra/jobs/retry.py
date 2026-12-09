"""Retry a job run with tenacity: growing pauses, every failure logged, the last one kept."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_incrementing,
)

logger = logging.getLogger(__name__)

JobRun = Callable[[uuid.UUID], Awaitable[object]]


def _log_failure(job_id: uuid.UUID) -> Callable[[RetryCallState], None]:
    def log(state: RetryCallState) -> None:
        outcome = state.outcome
        if outcome is not None and outcome.failed:
            logger.error(
                "publish job %s failed (run %d)",
                job_id,
                state.attempt_number,
                exc_info=outcome.exception(),
            )

    return log


async def run_with_retries(
    run: JobRun,
    job_id: uuid.UUID,
    *,
    max_runs: int,
    retry_delay_seconds: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Run the job until it returns or `max_runs` runs failed.

    The pause before run n+1 is `retry_delay_seconds` times n. Failures are logged, never
    raised: the job records its own failure. Cancellation is not a failure and propagates.
    """
    retrying = AsyncRetrying(
        stop=stop_after_attempt(max_runs),
        wait=wait_incrementing(
            start=retry_delay_seconds, increment=retry_delay_seconds
        ),
        retry=retry_if_exception_type(Exception),
        after=_log_failure(job_id),
        retry_error_callback=lambda _state: None,
        sleep=sleep,
    )
    await retrying(run, job_id)
