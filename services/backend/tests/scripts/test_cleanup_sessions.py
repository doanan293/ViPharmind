import pytest

import cleanup_sessions
from pharma_agent.infra.auth.session_cleanup import AccountCleanup


def test_cleanup_sessions_uses_the_session_lifetime(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, int]] = []

    async def fake_cleanup(
        conninfo: str, *, session_lifetime_seconds: int
    ) -> AccountCleanup:
        calls.append((conninfo, session_lifetime_seconds))
        return AccountCleanup(sessions=4, codes=2, rate_limit_buckets=3)

    monkeypatch.setattr(cleanup_sessions, "clean_account_tables", fake_cleanup)
    monkeypatch.setenv("PHARMA_AUTH__SESSION_LIFETIME_SECONDS", "3600")
    monkeypatch.setenv(
        "PHARMA_POSTGRES__DSN", "postgresql+psycopg://u:p@db.example:5432/app"
    )

    assert cleanup_sessions.main([]) == 0

    out = capsys.readouterr().out
    assert "deleted 4 sessions older than 3600 seconds" in out
    assert "deleted 2 codes and 3 rate limit buckets" in out
    assert calls == [("postgresql://u:p@db.example:5432/app", 3600)]
