"""Auth must not hold a database connection while a chat answer streams."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import override

import pytest
from sqlalchemy.pool import QueuePool

from pharma_agent.application.chat.graph import build_chat_graph
from pharma_agent.application.chat.runner import ChatTurnRunner
from pharma_agent.application.chat.service import ChatService, MemoryPolicy
from pharma_agent.domain.agent.budget import BudgetLimits
from pharma_agent.domain.llm.models import ChatMessage, LlmRole, StreamDelta
from pharma_agent.domain.shared.clock import SystemClock
from tests.api.postgres_app import (
    csrf_header,
    new_email,
    postgres_app,
    verified_register,
)
from tests.api.test_chat_api import script_turn
from tests.domain.factories import make_hit
from tests.fakes import FakeLlm, FakeRetriever, build_deps
from tests.memory_repository import InMemoryConversationRepository

pytestmark = pytest.mark.integration


class WaitingLlm(FakeLlm):
    """Holds the answer stream open until the test lets it go."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    @override
    async def stream(
        self, role: LlmRole, messages: Sequence[ChatMessage]
    ) -> AsyncIterator[StreamDelta]:
        self.started.set()
        await self.release.wait()
        async for delta in super().stream(role, messages):
            yield delta


async def test_auth_connection_is_returned_before_the_chat_stream_starts(
    migrated_dsn: str,
) -> None:
    llm = WaitingLlm()
    script_turn(llm)
    chat = ChatService(
        ChatTurnRunner(
            build_chat_graph(),
            build_deps(llm, FakeRetriever(*[[make_hit("c0", fusion=0.9)]] * 10)),
            BudgetLimits(),
        ),
        InMemoryConversationRepository(),
        SystemClock(),
        MemoryPolicy(),
    )
    email = new_email()
    async with postgres_app(migrated_dsn, chat=chat) as (client, database, outbox):
        await verified_register(client, outbox, email)
        stream = asyncio.create_task(
            client.post(
                "/api/v1/chat/stream",
                json={"message": "Paracetamol?"},
                headers=csrf_header(client),
            )
        )
        await asyncio.wait_for(llm.started.wait(), timeout=10)
        pool = database.engine.pool
        assert isinstance(pool, QueuePool)
        checked_out = pool.checkedout()
        llm.release.set()
        response = await stream
    assert response.status_code == 200
    assert checked_out == 0
