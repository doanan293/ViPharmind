"""Rate limits taken together: all of them or none."""

from dataclasses import dataclass

from pharma_agent.application.errors import RateLimited
from pharma_agent.domain.account.ports import RateLimiter

HOUR = 3600


@dataclass(frozen=True)
class Limit:
    """One counter: at most `limit` actions per `window_seconds` for `key`."""

    key: str
    limit: int
    window_seconds: int


class LimitSlots:
    """Takes several limits at once and gives all of them back on request."""

    def __init__(self, limiter: RateLimiter) -> None:
        """Count through `limiter`."""
        self._limiter = limiter

    async def take_all(self, limits: list[Limit]) -> list[Limit]:
        """Take one action from every limit, or from none of them.

        Each limit is taken atomically, so parallel requests cannot all slip under it.

        Returns:
            The limits taken, to pass to `release_all` if the work they paid for fails.

        Raises:
            RateLimited: If a limit is spent; the ones taken before it are given back.
        """
        taken: list[Limit] = []
        for item in limits:
            retry_after = await self._limiter.acquire(
                item.key, limit=item.limit, window_seconds=item.window_seconds
            )
            if retry_after is not None:
                await self.release_all(taken)
                raise RateLimited(retry_after)
            taken.append(item)
        return taken

    async def release_all(self, taken: list[Limit]) -> None:
        """Give back one action on every limit in `taken`."""
        for item in taken:
            await self._limiter.release(item.key, window_seconds=item.window_seconds)
