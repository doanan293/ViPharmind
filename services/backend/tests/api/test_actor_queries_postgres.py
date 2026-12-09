"""Building the acting user for a request stays within a few queries."""

from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import event

from pharma_agent.api.dependencies import actor_dependency
from pharma_agent.domain.access.models import Actor
from tests.api.postgres_app import new_email, postgres_app, verified_register

pytestmark = pytest.mark.integration

MAX_ACTOR_QUERIES = 3


def add_probe(app: FastAPI) -> None:
    current_actor = actor_dependency(app.state.auth)

    @app.get("/probe")
    async def probe(actor: Annotated[Actor, Depends(current_actor)]) -> dict[str, str]:
        return {"user_id": actor.user_id.hex}


async def test_building_an_actor_issues_at_most_three_queries(
    migrated_dsn: str,
) -> None:
    email = new_email()
    async with postgres_app(migrated_dsn, configure=add_probe) as (
        client,
        database,
        outbox,
    ):
        await verified_register(client, outbox, email)
        statements: list[str] = []

        def count(*args: object) -> None:
            statements.append(str(args[2]))

        event.listen(database.engine.sync_engine, "before_cursor_execute", count)
        try:
            response = await client.get("/probe")
        finally:
            event.remove(database.engine.sync_engine, "before_cursor_execute", count)
    assert response.status_code == 200
    assert len(statements) <= MAX_ACTOR_QUERIES, statements
