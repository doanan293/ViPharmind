import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from pharma_agent.domain.account.ports import AccountCleanup
from pharma_agent.infra.auth.session_cleanup import PostgresSessionCleaner
from pharma_agent.infra.auth.superadmin import Superadmins
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.persistence.postgres.tables import (
    AccessTokenTable,
    UserTable,
)

pytestmark = pytest.mark.integration

LIFETIME = 7 * 24 * 3600


@pytest.fixture
async def database(migrated_dsn: str) -> AsyncGenerator[Database]:
    db = Database(migrated_dsn, pool_size=2)
    async with db.engine.begin() as connection:
        await connection.execute(text("TRUNCATE access_tokens"))
    yield db
    await db.dispose()


async def test_only_expired_sessions_are_deleted(database: Database) -> None:
    user_id = uuid.uuid4()
    now = datetime.now(UTC)
    async with database.sessions.begin() as session:
        session.add(
            UserTable(
                id=user_id,
                email=f"{user_id.hex[:12]}@example.com",
                hashed_password="x",
            )
        )
        await session.flush()
        session.add_all(
            [
                AccessTokenTable(
                    token="expired-token",
                    user_id=user_id,
                    created_at=now - timedelta(seconds=LIFETIME + 60),
                ),
                AccessTokenTable(
                    token="fresh-token",
                    user_id=user_id,
                    created_at=now - timedelta(seconds=LIFETIME - 60),
                ),
            ]
        )
    cleaner = PostgresSessionCleaner(database.sessions)

    first = await cleaner.clean(session_lifetime_seconds=LIFETIME)
    assert first.sessions == 1

    async with database.sessions() as session:
        remaining = (
            (await session.execute(text("SELECT token FROM access_tokens")))
            .scalars()
            .all()
        )
    assert remaining == ["fresh-token"]
    second = await cleaner.clean(session_lifetime_seconds=LIFETIME)
    assert second.sessions == 0


async def test_stale_codes_and_buckets_are_deleted(database: Database) -> None:
    async with database.engine.begin() as connection:
        await connection.execute(text("TRUNCATE one_time_codes, rate_limit_buckets"))
        await connection.execute(
            text(
                "INSERT INTO one_time_codes "
                "(id, purpose, channel, destination, code_hash, expires_at) VALUES "
                "(gen_random_uuid(), 'verify_email', 'email', 'a@b.c', 'x', "
                "now() - interval '2 days'),"
                "(gen_random_uuid(), 'verify_email', 'email', 'a@b.c', 'y', "
                "now() + interval '5 minutes')"
            )
        )
        await connection.execute(
            text(
                "INSERT INTO rate_limit_buckets (key, window_start, count) VALUES "
                "('old', now() - interval '2 days', 1), ('new', now(), 1)"
            )
        )

    cleaner = PostgresSessionCleaner(database.sessions)
    assert await cleaner.clean(session_lifetime_seconds=LIFETIME) == AccountCleanup(
        sessions=0, codes=1, rate_limit_buckets=1
    )
    assert await cleaner.clean(session_lifetime_seconds=LIFETIME) == AccountCleanup(
        sessions=0, codes=0, rate_limit_buckets=0
    )


async def test_cleanup_runs_on_the_pool_and_gives_the_connection_back(
    database: Database,
) -> None:
    await PostgresSessionCleaner(database.sessions).clean(
        session_lifetime_seconds=LIFETIME
    )
    pool = database.engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0
    assert pool.checkedin() >= 1


async def test_superadmin_is_granted_listed_and_revoked_by_email(
    database: Database,
) -> None:
    email = f"{uuid.uuid4().hex[:12]}@example.com"
    async with database.sessions.begin() as session:
        session.add(UserTable(id=uuid.uuid4(), email=email, hashed_password="x"))
    superadmins = Superadmins(database.sessions)

    assert await superadmins.set(f"  {email.upper()} ", granted=True) is True
    assert email in await superadmins.emails()
    assert await superadmins.set(email, granted=False) is True
    assert email not in await superadmins.emails()
    assert await superadmins.set("nobody@example.com", granted=True) is False
