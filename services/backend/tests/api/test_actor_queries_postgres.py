"""Building the acting user for a request stays within a few queries."""

from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import event, text

from pharma_agent.api.dependencies import actor_dependency
from pharma_agent.domain.access.models import Actor
from tests.api.postgres_app import new_email, postgres_app, verified_register

pytestmark = pytest.mark.integration

MAX_ACTOR_QUERIES = 3
# A session untouched for SESSION_TOUCH_INTERVAL also gets an UPDATE of last_used_at and the refresh SELECT the ORM runs after it.
MAX_STALE_SESSION_QUERIES = MAX_ACTOR_QUERIES + 2


def add_probe(app: FastAPI) -> None:
    current_actor = actor_dependency(app.state.auth)

    @app.get("/probe")
    async def probe(actor: Annotated[Actor, Depends(current_actor)]) -> dict[str, str]:
        return {"user_id": actor.user_id.hex}


async def probe_statements(migrated_dsn: str, *, stale_session: bool) -> list[str]:
    email = new_email()
    async with postgres_app(migrated_dsn, configure=add_probe) as (
        client,
        database,
        outbox,
    ):
        await verified_register(client, outbox, email)
        if stale_session:
            async with database.engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE access_tokens SET last_used_at = now() - interval '1 day' "
                        'WHERE user_id = (SELECT id FROM "user" WHERE email = :email)'
                    ),
                    {"email": email},
                )
        statements: list[str] = []

        def count(*args: object) -> None:
            statements.append(str(args[2]))

        event.listen(database.engine.sync_engine, "before_cursor_execute", count)
        try:
            response = await client.get("/probe")
        finally:
            event.remove(database.engine.sync_engine, "before_cursor_execute", count)
    assert response.status_code == 200
    return statements


async def test_building_an_actor_issues_at_most_three_queries(
    migrated_dsn: str,
) -> None:
    statements = await probe_statements(migrated_dsn, stale_session=False)
    assert len(statements) <= MAX_ACTOR_QUERIES, statements


async def test_building_an_actor_for_a_stale_session_issues_at_most_five_queries(
    migrated_dsn: str,
) -> None:
    statements = await probe_statements(migrated_dsn, stale_session=True)
    assert len(statements) <= MAX_STALE_SESSION_QUERIES, statements
    assert any(s.startswith("UPDATE access_tokens") for s in statements), statements
