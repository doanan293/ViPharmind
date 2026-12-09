"""Retention for account tables, over the engine's pool.

fastapi-users ignores expired access tokens but never deletes them; one-time codes and
rate-limit buckets are useless a day after they expire.
"""

from sqlalchemy import CursorResult, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.domain.account.ports import AccountCleanup

_DELETE_EXPIRED = text(
    "DELETE FROM access_tokens "
    "WHERE created_at < now() - make_interval(secs => :lifetime_seconds)"
)
_DELETE_STALE_CODES = text(
    "DELETE FROM one_time_codes WHERE expires_at < now() - interval '1 day'"
)
# The longest window is one hour, so a day-old bucket never limits anything.
_DELETE_STALE_BUCKETS = text(
    "DELETE FROM rate_limit_buckets WHERE window_start < now() - interval '1 day'"
)


def _deleted(result: object) -> int:
    return result.rowcount if isinstance(result, CursorResult) else 0


class PostgresSessionCleaner:
    """`SessionCleaner` over a session factory: one short transaction per run."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Run on connections from the pool behind `sessions`."""
        self._sessions = sessions

    async def clean(self, *, session_lifetime_seconds: int) -> AccountCleanup:
        """Delete expired sessions, and codes and buckets stale for over a day.

        `DatabaseStrategy` treats exactly these access tokens as expired (`created_at`
        before now minus the lifetime), so deleting them never logs out a valid session.
        """
        async with self._sessions.begin() as session:
            sessions = await session.execute(
                _DELETE_EXPIRED, {"lifetime_seconds": session_lifetime_seconds}
            )
            codes = await session.execute(_DELETE_STALE_CODES)
            buckets = await session.execute(_DELETE_STALE_BUCKETS)
        return AccountCleanup(
            sessions=_deleted(sessions),
            codes=_deleted(codes),
            rate_limit_buckets=_deleted(buckets),
        )
