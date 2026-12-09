"""Wiring of the account upkeep: daily maintenance, session cleanup and superadmin rights."""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.api.composition.clients import open_database
from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.maintenance.service import Maintenance
from pharma_agent.domain.account.ports import SessionCleaner
from pharma_agent.infra.auth.session_cleanup import PostgresSessionCleaner
from pharma_agent.infra.auth.superadmin import Superadmins
from pharma_agent.shared.settings import Settings

# Scripts run one statement at a time.
SCRIPT_POOL_SIZE = 1


def build_maintenance(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    *,
    collections: CollectionService,
) -> Maintenance:
    """The daily maintenance run over the service's pool."""
    return Maintenance(
        cleaner=PostgresSessionCleaner(sessions),
        session_lifetime_seconds=settings.auth.session_lifetime_seconds,
        collections=collections,
    )


@dataclass(frozen=True)
class AccountUpkeep:
    """What the account scripts use: the cleanup and the superadmin flag."""

    cleaner: SessionCleaner
    superadmins: Superadmins


@asynccontextmanager
async def open_account_upkeep(settings: Settings) -> AsyncGenerator[AccountUpkeep]:
    """The account upkeep over a one-connection pool, closed on exit."""
    async with AsyncExitStack() as stack:
        database = open_database(settings, stack, pool_size=SCRIPT_POOL_SIZE)
        yield AccountUpkeep(
            cleaner=PostgresSessionCleaner(database.sessions),
            superadmins=Superadmins(database.sessions),
        )
