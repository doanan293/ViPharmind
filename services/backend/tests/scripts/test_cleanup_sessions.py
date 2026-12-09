from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import pytest

import cleanup_sessions
from pharma_agent.domain.account.ports import AccountCleanup
from pharma_agent.shared.settings import Settings


@dataclass
class RecordingCleaner:
    lifetimes: list[int] = field(default_factory=list)

    async def clean(self, *, session_lifetime_seconds: int) -> AccountCleanup:
        self.lifetimes.append(session_lifetime_seconds)
        return AccountCleanup(sessions=4, codes=2, rate_limit_buckets=3)


@dataclass(frozen=True)
class Upkeep:
    cleaner: RecordingCleaner


def test_cleanup_sessions_uses_the_session_lifetime(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cleaner = RecordingCleaner()
    dsns: list[str] = []

    @asynccontextmanager
    async def fake_upkeep(settings: Settings) -> AsyncGenerator[Upkeep]:
        dsns.append(settings.postgres.dsn)
        yield Upkeep(cleaner)

    monkeypatch.setattr(cleanup_sessions, "open_account_upkeep", fake_upkeep)
    monkeypatch.setenv("PHARMA_AUTH__SESSION_LIFETIME_SECONDS", "3600")
    monkeypatch.setenv(
        "PHARMA_POSTGRES__DSN", "postgresql+psycopg://u:p@db.example:5432/app"
    )

    assert cleanup_sessions.main([]) == 0

    out = capsys.readouterr().out
    assert "deleted 4 sessions older than 3600 seconds" in out
    assert "deleted 2 codes and 3 rate limit buckets" in out
    assert cleaner.lifetimes == [3600]
    assert dsns == ["postgresql+psycopg://u:p@db.example:5432/app"]
