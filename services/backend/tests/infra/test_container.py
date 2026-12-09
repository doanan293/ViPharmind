import asyncio
import dataclasses
import uuid
from typing import Any, ClassVar, override

import httpx
import pytest
from openai import AsyncOpenAI
from qdrant_client import AsyncQdrantClient

from pharma_agent.api.composition.container import (
    CORPUS_NOT_READY,
    Container,
    open_container,
)
from pharma_agent.infra.jobs.inprocess import InProcessDispatcher
from pharma_agent.shared.settings import Settings

pytestmark = pytest.mark.integration


async def test_container_without_llm_serves_conversations_only(
    migrated_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHARMA_POSTGRES__DSN", migrated_dsn)
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    monkeypatch.delenv("PHARMA_LLM__DEFAULT__API_KEY", raising=False)
    async with open_container(Settings(_env_file=None)) as container:
        assert container.chat is None and container.summarizer is None
        assert container.feedback is not None
        assert await container.health_checks["postgres"]() is True
        assert container.health_reasons == {}
        page = await container.conversations.list_conversations("a" * 32, limit=5)
        assert page.items == [] and page.next_cursor is None


async def test_container_with_llm_builds_chat_and_corpus_check(
    migrated_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHARMA_POSTGRES__DSN", migrated_dsn)
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__API_KEY", "sk-test")
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__MODEL", "Qwen/Qwen3.5-9B")
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    # Nothing listens on the discard port, so the Qdrant call fails fast.
    monkeypatch.setenv("PHARMA_QDRANT__URL", "http://127.0.0.1:9")
    async with open_container(Settings(_env_file=None)) as container:
        assert container.chat is not None and container.summarizer is not None
        assert container.maintenance is not None
        assert set(container.health_checks) == {"postgres", "corpus"}
        assert container.health_reasons == {"corpus": CORPUS_NOT_READY}
        assert await container.health_checks["corpus"]() is False


async def test_closing_the_container_stops_the_jobs_still_running(
    migrated_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHARMA_POSTGRES__DSN", migrated_dsn)
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    monkeypatch.delenv("PHARMA_LLM__DEFAULT__API_KEY", raising=False)
    async with open_container(
        Settings(_env_file=None), job_drain_timeout_seconds=0.05
    ) as container:
        assert container.publishing is not None
        dispatcher = container.publishing.dispatcher
        assert isinstance(dispatcher, InProcessDispatcher)
        # No such job: every run fails and the next waits out its retry delay.
        await dispatcher.enqueue(uuid.uuid4())
        await asyncio.sleep(0)
        assert dispatcher.running
    assert not dispatcher.running


class CountingHttpClient(httpx.AsyncClient):
    """An httpx client that counts how many were built and closed."""

    built: ClassVar[list["CountingHttpClient"]] = []
    closed: ClassVar[list["CountingHttpClient"]] = []

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        CountingHttpClient.built.append(self)

    @override
    async def aclose(self) -> None:
        CountingHttpClient.closed.append(self)
        await super().aclose()


def _count_clients(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count Qdrant and OpenAI clients built and closed in this test."""
    counts = {
        "qdrant": 0,
        "qdrant_closed": 0,
        "openai": 0,
        "openai_closed": 0,
    }
    qdrant_init = AsyncQdrantClient.__init__
    qdrant_close = AsyncQdrantClient.close
    openai_init = AsyncOpenAI.__init__
    openai_close = AsyncOpenAI.close

    def build_qdrant(self: AsyncQdrantClient, *args: Any, **kwargs: Any) -> None:
        counts["qdrant"] += 1
        qdrant_init(self, *args, **kwargs)

    async def close_qdrant(self: AsyncQdrantClient, **kwargs: Any) -> None:
        counts["qdrant_closed"] += 1
        await qdrant_close(self, **kwargs)

    def build_openai(self: AsyncOpenAI, *args: Any, **kwargs: Any) -> None:
        counts["openai"] += 1
        openai_init(self, *args, **kwargs)

    async def close_openai(self: AsyncOpenAI) -> None:
        counts["openai_closed"] += 1
        await openai_close(self)

    monkeypatch.setattr(AsyncQdrantClient, "__init__", build_qdrant)
    monkeypatch.setattr(AsyncQdrantClient, "close", close_qdrant)
    monkeypatch.setattr(AsyncOpenAI, "__init__", build_openai)
    monkeypatch.setattr(AsyncOpenAI, "close", close_openai)
    CountingHttpClient.built.clear()
    CountingHttpClient.closed.clear()
    monkeypatch.setattr(httpx, "AsyncClient", CountingHttpClient)
    return counts


async def test_one_process_builds_one_client_of_each_kind_and_closes_them(
    migrated_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHARMA_LANGFUSE__PUBLIC_KEY", raising=False)
    settings = Settings(
        _env_file=None,
        postgres={"dsn": migrated_dsn},
        llm={"default": {"api_key": "sk-test", "model": "Qwen/Qwen3.5-9B"}},
        auth={"otp_secret": "o" * 40},
        email={"provider": "resend", "resend_api_key": "re_test"},
        retrieval={"rerank": {"protocol": "none"}},
        qdrant={"url": "http://127.0.0.1:9", "check_compatibility": False},
    )
    counts = _count_clients(monkeypatch)

    async with open_container(settings) as container:
        assert container.chat is not None and container.account is not None
        assert counts["qdrant"] == 1
        # The LLM builds its clients on first use; this one is the embedding client.
        assert counts["openai"] == 1
        assert len(CountingHttpClient.built) == 1

    assert (counts["qdrant_closed"], counts["openai_closed"]) == (1, 1)
    assert CountingHttpClient.closed == CountingHttpClient.built


def test_services_built_in_every_process_are_required() -> None:
    fields = {f.name: f for f in dataclasses.fields(Container)}
    always_built = {
        "sessions",
        "conversations",
        "organizations",
        "collections",
        "content",
        "publishing",
        "maintenance",
        "feedback",
    }
    optional = {
        name
        for name in always_built
        if fields[name].default is not dataclasses.MISSING
        or "None" in str(fields[name].type)
    }
    assert optional == set()
