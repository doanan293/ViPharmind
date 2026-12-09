import asyncio
import logging
import uuid

import pytest

from pharma_agent.infra.jobs.retry import run_with_retries

JOB = uuid.uuid4()


async def test_a_failing_run_is_retried_with_growing_pauses_until_it_succeeds() -> None:
    calls: list[uuid.UUID] = []
    pauses: list[float] = []

    async def run(job_id: uuid.UUID) -> None:
        calls.append(job_id)
        if len(calls) < 3:
            raise RuntimeError("embedding endpoint unavailable")

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    await run_with_retries(run, JOB, max_runs=5, retry_delay_seconds=2.0, sleep=sleep)
    assert calls == [JOB, JOB, JOB]
    assert pauses == [2.0, 4.0]


async def test_the_last_failure_is_logged_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run(_job_id: uuid.UUID) -> None:
        raise RuntimeError("always down")

    async def sleep(_seconds: float) -> None:
        return None

    with caplog.at_level(logging.ERROR):
        await run_with_retries(run, JOB, max_runs=3, retry_delay_seconds=1, sleep=sleep)
    failures = [r for r in caplog.records if "failed (run" in r.getMessage()]
    assert [r.getMessage() for r in failures] == [
        f"publish job {JOB} failed (run {n})" for n in (1, 2, 3)
    ]
    assert all(r.exc_info is not None for r in failures)


async def test_a_cancelled_run_is_not_retried() -> None:
    calls = 0

    async def run(_job_id: uuid.UUID) -> None:
        nonlocal calls
        calls += 1
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_with_retries(run, JOB, max_runs=3, retry_delay_seconds=0)
    assert calls == 1
