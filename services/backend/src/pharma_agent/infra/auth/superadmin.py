"""Grant and revoke superadmin from the server, never from the web UI (spec §2)."""

from sqlalchemy import CursorResult, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_SET = text(
    'UPDATE "user" SET is_superuser = :granted WHERE lower(email) = lower(:email)'
)
_LIST = text('SELECT email FROM "user" WHERE is_superuser ORDER BY email')


class Superadmins:
    """The superadmin flag of accounts, over the engine's pool."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Run on connections from the pool behind `sessions`."""
        self._sessions = sessions

    async def set(self, email: str, *, granted: bool) -> bool:
        """Set the flag on the account with `email`; False when no such account exists."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                _SET, {"granted": granted, "email": email.strip()}
            )
        return isinstance(result, CursorResult) and result.rowcount == 1

    async def emails(self) -> list[str]:
        """Emails of every superadmin account, sorted."""
        async with self._sessions() as session:
            return list((await session.execute(_LIST)).scalars())
