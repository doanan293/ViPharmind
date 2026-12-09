"""Daily upkeep that Vercel Cron triggers through the API.

It runs the same code as `python scripts/cleanup_sessions.py` and `python scripts/corpus.py
purge-deleted`, inside one function call, so the purge gets a time budget well under the
function's maxDuration (300 s); collections it does not reach wait for the next day.
"""

from datetime import timedelta
from typing import Protocol

from pydantic import BaseModel

from pharma_agent.domain.account.ports import SessionCleaner

PURGE_BUDGET = timedelta(seconds=180)


class DeletedCollectionPurger(Protocol):
    """Purges soft-deleted collections; the collection service is one."""

    async def purge_deleted(self, *, budget: timedelta | None = None) -> int:
        """Purge deleted collections until `budget` is spent; return how many."""
        ...


class MaintenanceReport(BaseModel):
    """Rows and collections one maintenance run removed."""

    sessions_deleted: int
    codes_deleted: int
    rate_limit_buckets_deleted: int
    collections_purged: int


class Maintenance:
    """Account table cleanup and the purge of deleted collections, as one daily run."""

    def __init__(
        self,
        *,
        cleaner: SessionCleaner,
        session_lifetime_seconds: int,
        collections: DeletedCollectionPurger,
        purge_budget: timedelta = PURGE_BUDGET,
    ) -> None:
        """Purge collections until `purge_budget` is spent; the rest wait a day."""
        self._cleaner = cleaner
        self._session_lifetime_seconds = session_lifetime_seconds
        self._collections = collections
        self._purge_budget = purge_budget

    async def run(self) -> MaintenanceReport:
        """Clean the account tables, then purge deleted collections in the budget."""
        accounts = await self._cleaner.clean(
            session_lifetime_seconds=self._session_lifetime_seconds
        )
        purged = await self._collections.purge_deleted(budget=self._purge_budget)
        return MaintenanceReport(
            sessions_deleted=accounts.sessions,
            codes_deleted=accounts.codes,
            rate_limit_buckets_deleted=accounts.rate_limit_buckets,
            collections_purged=purged,
        )
