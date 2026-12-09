import asyncio
import uuid

import pytest

from pharma_agent.api.composition import container as container_module
from pharma_agent.api.composition.container import CORPUS_NOT_READY, open_container
from pharma_agent.infra.jobs.inprocess import InProcessDispatcher
from pharma_agent.shared.settings import Settings

pytestmark = pytest.mark.integration


async def test_container_without_llm_serves_conversations_only(
    migrated_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHARMA_POSTGRES__DSN", migrated_dsn)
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
    monkeypatch.delenv("PHARMA_LLM__DEFAULT__API_KEY", raising=False)
    monkeypatch.setattr(container_module, "JOB_DRAIN_TIMEOUT_SECONDS", 0.05)
    async with open_container(Settings(_env_file=None)) as container:
        assert container.publishing is not None
        dispatcher = container.publishing.dispatcher
        assert isinstance(dispatcher, InProcessDispatcher)
        # No such job: every run fails and the next waits out its retry delay.
        await dispatcher.enqueue(uuid.uuid4())
        await asyncio.sleep(0)
        assert dispatcher.running
    assert not dispatcher.running
