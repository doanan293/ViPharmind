from datetime import timedelta

from pharma_agent.application.maintenance.service import Maintenance, MaintenanceReport
from pharma_agent.domain.account.ports import AccountCleanup


class RecordingCleaner:
    def __init__(self) -> None:
        self.lifetimes: list[int] = []

    async def clean(self, *, session_lifetime_seconds: int) -> AccountCleanup:
        self.lifetimes.append(session_lifetime_seconds)
        return AccountCleanup(sessions=3, codes=2, rate_limit_buckets=1)


class RecordingPurger:
    def __init__(self) -> None:
        self.budgets: list[timedelta | None] = []

    async def purge_deleted(self, *, budget: timedelta | None = None) -> int:
        self.budgets.append(budget)
        return 4


async def test_a_run_cleans_the_account_tables_then_purges_within_the_budget() -> None:
    cleaner, purger = RecordingCleaner(), RecordingPurger()
    maintenance = Maintenance(
        cleaner=cleaner,
        session_lifetime_seconds=3600,
        collections=purger,
        purge_budget=timedelta(seconds=30),
    )

    assert await maintenance.run() == MaintenanceReport(
        sessions_deleted=3,
        codes_deleted=2,
        rate_limit_buckets_deleted=1,
        collections_purged=4,
    )
    assert cleaner.lifetimes == [3600]
    assert purger.budgets == [timedelta(seconds=30)]
