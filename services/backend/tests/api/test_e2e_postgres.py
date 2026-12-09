"""HTTP → cookie session → ChatService → Postgres repository, with the fake LLM/retriever
of Plan 1."""

import asyncio
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select

from pharma_agent.api.app import create_app
from pharma_agent.api.composition.accounts import build_account_service
from pharma_agent.api.composition.container import Container
from pharma_agent.application.chat.graph import build_chat_graph
from pharma_agent.application.chat.runner import ChatTurnRunner
from pharma_agent.application.chat.service import ChatService, MemoryPolicy
from pharma_agent.application.conversation.service import ConversationService
from pharma_agent.application.feedback.service import FeedbackService
from pharma_agent.domain.agent.budget import BudgetLimits
from pharma_agent.domain.observability.tracing import NullTracing
from pharma_agent.domain.shared.clock import SystemClock
from pharma_agent.infra.persistence.postgres.citation_reader import (
    PostgresCitationReader,
)
from pharma_agent.infra.persistence.postgres.conversation_repository import (
    PostgresConversationRepository,
)
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.persistence.postgres.feedback_repository import (
    PostgresFeedbackRepository,
)
from pharma_agent.infra.persistence.postgres.tables import (
    FeedbackTable,
    MessageTable,
)
from pharma_agent.shared.settings import MAX_CONCURRENT_HASHES, Settings
from tests.api.asgi import running
from tests.api.database_services import build_database_services
from tests.api.harness import ui_chunks
from tests.api.postgres_app import AppOutbox, csrf_header
from tests.api.test_chat_api import script_turn
from tests.contract.invariants import assert_stream_invariants
from tests.corpus_rows import hit_for, seed_cited_release
from tests.fakes import FakeLlm, FakeRetriever, build_deps

pytestmark = pytest.mark.integration


def _e2e_app(
    migrated_dsn: str, llm: FakeLlm, outbox: AppOutbox
) -> tuple[FastAPI, dict[str, Database]]:
    """The app over the migrated database, with the scripted LLM and the outbox wired in."""
    settings = Settings(
        _env_file=None,
        auth={"jwt_secret": "s" * 40, "csrf_secret": "c" * 40, "otp_secret": "o" * 40},
        postgres={"dsn": migrated_dsn},
    )
    database_holder: dict[str, Database] = {}

    @asynccontextmanager
    async def factory(resolved: Settings) -> AsyncGenerator[Container]:
        database = Database(resolved.postgres.dsn, pool_size=2)
        database_holder["db"] = database
        repo = PostgresConversationRepository(database.sessions)
        seeded = await seed_cited_release(database.sessions)
        runner = ChatTurnRunner(
            build_chat_graph(),
            build_deps(llm, FakeRetriever([hit_for(seeded)])),
            BudgetLimits(),
        )
        clock = SystemClock()
        feedback_repository = PostgresFeedbackRepository(database.sessions)
        gate = asyncio.Semaphore(MAX_CONCURRENT_HASHES)
        services = build_database_services(
            resolved, database.sessions, email=outbox.email
        )
        try:
            yield Container(
                organizations=services.organizations,
                collections=services.collections,
                content=services.content,
                publishing=services.publishing,
                maintenance=services.maintenance,
                password_gate=gate,
                sessions=database.sessions,
                conversations=ConversationService(
                    repo,
                    clock,
                    feedback=feedback_repository,
                    citations=PostgresCitationReader(database.sessions),
                ),
                chat=ChatService(runner, repo, clock, MemoryPolicy()),
                feedback=FeedbackService(
                    repo, feedback_repository, NullTracing(), clock
                ),
                account=build_account_service(
                    resolved,
                    database.sessions,
                    clock=clock,
                    password_gate=gate,
                    email=outbox.email,
                    sms=outbox.sms,
                ),
                health_checks={"postgres": database.ping},
            )
        finally:
            await database.dispose()

    return create_app(settings, container_factory=factory), database_holder


async def _register_and_sign_in(
    client: AsyncClient, outbox: AppOutbox, email: str, password: str
) -> None:
    """Anonymous chat is refused; register, verify the email code and sign in."""
    anonymous = await client.post("/api/v1/chat", json={"message": "hi"})
    assert anonymous.status_code == 401
    assert anonymous.headers["content-type"] == "application/problem+json"
    assert anonymous.json()["code"] == "UNAUTHORIZED"
    registered = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": "An"},
    )
    assert registered.status_code == 201, registered.text
    duplicate = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )
    assert duplicate.status_code == 400
    assert duplicate.json()["code"] == "REGISTER_USER_ALREADY_EXISTS"
    wrong_password = await client.post(
        "/api/v1/auth/cookie/login",
        data={"username": email, "password": "wrong-password"},
    )
    assert wrong_password.status_code == 400
    assert wrong_password.json()["code"] == "LOGIN_BAD_CREDENTIALS"
    verified = await client.post(
        "/api/v1/auth/email/verify",
        json={
            "email": email,
            "code": outbox.email.last_code(email),
            "password": password,
        },
    )
    assert verified.status_code == 204, verified.text
    client.cookies.clear()
    login = await client.post(
        "/api/v1/auth/cookie/login",
        data={"username": email, "password": password},
    )
    assert login.status_code == 204, login.text


async def test_register_login_stream_and_persist(migrated_dsn: str) -> None:
    llm = FakeLlm()
    script_turn(llm)
    outbox = AppOutbox()
    app, database_holder = _e2e_app(migrated_dsn, llm, outbox)
    email, password = f"{uuid4().hex[:10]}@example.com", "S3cure-password!"
    async with running(app) as client:
        await _register_and_sign_in(client, outbox, email, password)
        me = await client.get("/api/v1/users/me")
        assert me.json()["display_name"] == "An"
        # The first GET set the CSRF cookie that unsafe requests echo in a header.
        headers = csrf_header(client)

        response = await client.post(
            "/api/v1/chat/stream",
            json={"message": "Paracetamol uống bao nhiêu?"},
            headers=headers,
        )
        chunks = ui_chunks(response.text)
        assert_stream_invariants(chunks)
        conversation_id = str(chunks[1]["data"]["id"])
        message_id = str(chunks[0]["messageId"])
        assert chunks[-1]["messageMetadata"]["persisted"] is True

        listed = await client.get("/api/v1/conversations")
        assert [item["id"] for item in listed.json()["items"]] == [conversation_id]
        messages = await client.get(f"/api/v1/conversations/{conversation_id}/messages")
        assert [m["role"] for m in messages.json()["items"]] == ["user", "assistant"]

        async with database_holder["db"].sessions() as session:
            message_count = (
                await session.execute(select(func.count()).select_from(MessageTable))
            ).scalar_one()
        assert message_count >= 2

        rated = await client.post(
            f"/api/v1/messages/{message_id}/feedback",
            headers=headers,
            json={"rating": "up", "note": "đúng"},
        )
        assert rated.status_code == 201, rated.text
        async with database_holder["db"].sessions() as session:
            feedback_rows = (
                await session.execute(
                    select(func.count())
                    .select_from(FeedbackTable)
                    .where(FeedbackTable.message_id == uuid.UUID(hex=message_id))
                )
            ).scalar_one()
        assert feedback_rows == 1
