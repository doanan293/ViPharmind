"""The checks behind `/health`: each one bounded in time, their results kept a few seconds."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol
from uuid import UUID

from pharma_agent.domain.corpus.ports import VectorIndex
from pharma_agent.domain.retrieval.ports import RetrievalError

logger = logging.getLogger(__name__)

HealthCheck = Callable[[], Awaitable[bool]]

# A check that has not answered by then counts as down, so /health answers within ~2 s.
HEALTH_CHECK_TIMEOUT_SECONDS = 2.0
# /health is public: results are reused this long, so polling cannot load the dependencies.
HEALTH_CACHE_SECONDS = 5.0


class HealthMonitor:
    """Runs the named checks concurrently, each under a timeout, and caches the results.

    A check that raises or times out counts as down. Concurrent callers share one run.
    """

    def __init__(
        self,
        checks: Mapping[str, HealthCheck],
        *,
        timeout_seconds: float = HEALTH_CHECK_TIMEOUT_SECONDS,
        cache_seconds: float = HEALTH_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Watch `checks`, read at each run, so checks added later are included."""
        self._checks = checks
        self._timeout_seconds = timeout_seconds
        self._cache_seconds = cache_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self._results: dict[str, bool] | None = None
        self._checked_at = 0.0

    async def results(self) -> dict[str, bool]:
        """Whether each check passed, from the last run if it is recent enough."""
        async with self._lock:
            fresh = self._clock() - self._checked_at < self._cache_seconds
            if self._results is None or not fresh:
                names = list(self._checks)
                passed = await asyncio.gather(
                    *(self._run(name, self._checks[name]) for name in names)
                )
                self._results = dict(zip(names, passed, strict=True))
                self._checked_at = self._clock()
            return dict(self._results)

    async def _run(self, name: str, check: HealthCheck) -> bool:
        try:
            return await asyncio.wait_for(check(), self._timeout_seconds)
        except TimeoutError:
            logger.warning("health check %s timed out", name)
            return False
        except Exception:
            logger.exception("health check %s failed", name)
            return False


class CorpusVerifier(Protocol):
    """The retriever's readiness check."""

    async def verify_corpus(
        self, *, embedding_model: str, dimension: int
    ) -> dict[UUID, UUID]:
        """The current release of each scoped collection; raises RetrievalError."""
        ...


def corpus_check(
    retriever: CorpusVerifier,
    index: VectorIndex,
    *,
    embedding_model: str,
    dimension: int,
) -> HealthCheck:
    """The `corpus` check: the retriever is ready and every current release has points.

    After an embedding-model switch the alias moves to the new, still empty collection;
    without the point count the corpus would read as ready and every search as empty.
    """

    async def check() -> bool:
        try:
            releases = await retriever.verify_corpus(
                embedding_model=embedding_model, dimension=dimension
            )
        except RetrievalError as exc:
            logger.warning("corpus not ready: %s", exc)
            return False
        for collection_id, release_id in releases.items():
            if await index.count_release(release_id) == 0:
                logger.warning(
                    "corpus not ready: release %s of collection %s has no points in %s",
                    release_id,
                    collection_id,
                    embedding_model,
                )
                return False
        return True

    return check
