"""Run jobs in the API process after the request returns: local development and tests.

A serverless host may freeze the process once it has answered, so production on Vercel uses
the inline dispatcher instead.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


class InProcessDispatcher:
    """JobDispatcher that runs each job in a background task of the API process.

    `run` raises while the job has attempts left, so this calls it again after a
    pause until it returns or `max_runs` (the job's max attempts) is reached.
    """

    def __init__(
        self,
        run: Callable[[uuid.UUID], Awaitable[object]],
        *,
        retry_delay_seconds: float = 5.0,
        max_runs: int = 10,
    ) -> None:
        """Retry a failed `run` up to `max_runs` times.

        The pause before run n+1 is `retry_delay_seconds` times n.
        """
        self._run = run
        self._retry_delay = retry_delay_seconds
        self._max_runs = max_runs
        # Strong references: asyncio keeps only weak ones to running tasks.
        self._tasks: set[asyncio.Task[None]] = set()

    async def enqueue(self, job_id: uuid.UUID) -> None:
        """Start the job in a background task and return at once."""
        task = asyncio.create_task(self._safely(job_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _safely(self, job_id: uuid.UUID) -> None:
        for attempt in range(1, self._max_runs + 1):
            try:
                await self._run(job_id)
                return
            except Exception:
                # The job records its own failure; nothing awaits this task.
                logger.exception("publish job %s failed (run %d)", job_id, attempt)
                if attempt < self._max_runs:
                    await asyncio.sleep(self._retry_delay * attempt)

    @property
    def running(self) -> bool:
        """Whether a job task has not finished yet."""
        return bool(self._tasks)

    async def drain(self, *, cancel_after: float | None = None) -> None:
        """Wait for every queued job; after `cancel_after` seconds, cancel those still running.

        Without a timeout it waits as long as the jobs take (tests, the E2E server). On
        shutdown a cancelled job stays open in the database; it goes stale and the next
        publish takes it over.
        """
        if cancel_after is None:
            while self._tasks:
                await asyncio.gather(*list(self._tasks))
            return
        tasks = list(self._tasks)
        if not tasks:
            return
        _, pending = await asyncio.wait(tasks, timeout=cancel_after)
        for task in pending:
            logger.warning("cancelling a publish job still running at shutdown")
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
