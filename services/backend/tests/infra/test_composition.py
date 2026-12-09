from contextlib import AsyncExitStack
from pathlib import Path
from uuid import uuid4

import pytest
from langfuse import get_client
from openai.resources.embeddings import AsyncEmbeddings

from pharma_agent.api.composition.agent import (
    build_application,
    build_retrieval_service,
)
from pharma_agent.api.composition.clients import open_database, open_qdrant
from pharma_agent.application.chat.runner import ChatTurnRunner
from pharma_agent.infra.llm.openai_adapter import OpenAiLlmAdapter
from pharma_agent.infra.observability.langfuse_retrieval import (
    LangfuseTracedReranker,
)
from pharma_agent.infra.retrieval.embedder import OpenAiEmbedder
from pharma_agent.infra.retrieval.llama_cpp_reranker import (
    NativeReranker,
    NoopReranker,
)
from pharma_agent.infra.retrieval.postgres_corpus import PostgresCorpusReader
from pharma_agent.infra.retrieval.qdrant_adapter import QdrantHybridRetriever
from pharma_agent.shared.settings import Settings
from tests.fakes import FakeEmbedder


async def test_build_application_wires_real_adapters(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__API_KEY", "sk-test")
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__MODEL", "Qwen/Qwen3.5-9B")
    monkeypatch.setenv("PHARMA_SKILLS_DIR", str(tmp_path))
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    async with AsyncExitStack() as stack:
        app = build_application(Settings(_env_file=None), stack)
        assert isinstance(app.runner, ChatTurnRunner)
        assert isinstance(app.deps.llm, OpenAiLlmAdapter)
        assert isinstance(app.retrieval.retriever, QdrantHybridRetriever)
        assert isinstance(app.retrieval.reranker, NativeReranker)


async def test_build_application_respects_rerank_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__API_KEY", "sk-test")
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__MODEL", "Qwen/Qwen3.5-9B")
    monkeypatch.setenv("PHARMA_RETRIEVAL__RERANK__PROTOCOL", "none")
    monkeypatch.setenv("PHARMA_SKILLS_DIR", str(tmp_path))
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    async with AsyncExitStack() as stack:
        app = build_application(Settings(_env_file=None), stack)
        assert isinstance(app.retrieval.reranker, NoopReranker)


def test_build_application_requires_llm_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHARMA_LLM__DEFAULT__API_KEY", raising=False)
    with pytest.raises(ValueError, match="api_key"):
        build_application(Settings(_env_file=None), AsyncExitStack())


async def test_langfuse_traces_embeddings_and_rerank(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    public_key = f"pk-test-{uuid4().hex}"
    environment = {
        "PHARMA_LLM__DEFAULT__API_KEY": "sk-test",
        "PHARMA_LLM__DEFAULT__MODEL": "Qwen/Qwen3.5-9B",
        "PHARMA_SKILLS_DIR": str(tmp_path),
        "PHARMA_QDRANT__CHECK_COMPATIBILITY": "false",
        "PHARMA_LANGFUSE__PUBLIC_KEY": public_key,
        "PHARMA_LANGFUSE__SECRET_KEY": "sk-test",
        "PHARMA_LANGFUSE__HOST": "http://langfuse.test",
        # Set here so build_application's setdefault leaves them for monkeypatch to undo.
        "LANGFUSE_PUBLIC_KEY": public_key,
        "LANGFUSE_SECRET_KEY": "sk-test",
        "LANGFUSE_HOST": "http://langfuse.test",
    }
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    async with AsyncExitStack() as stack:
        app = build_application(Settings(_env_file=None), stack)
        assert isinstance(app.retrieval.reranker, LangfuseTracedReranker)
        # The Langfuse OpenAI integration is installed when the app is built, before
        # any call.
        assert hasattr(AsyncEmbeddings.create, "__wrapped__")
    get_client(public_key=public_key).shutdown()


async def test_build_retrieval_service_reuses_the_clients_it_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    settings = Settings(_env_file=None)
    embedder = FakeEmbedder()

    async with AsyncExitStack() as stack:
        shared = open_database(settings, stack, pool_size=1)
        qdrant = open_qdrant(settings, stack)
        retrieval = build_retrieval_service(
            settings, stack, database=shared, qdrant=qdrant, embedder=embedder
        )
        assert isinstance(retrieval.retriever, QdrantHybridRetriever)
        assert isinstance(retrieval.reader, PostgresCorpusReader)
        assert retrieval.embedder is embedder


async def test_build_retrieval_service_opens_what_it_is_not_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_QDRANT__CHECK_COMPATIBILITY", "false")
    async with AsyncExitStack() as stack:
        retrieval = build_retrieval_service(Settings(_env_file=None), stack)
        assert isinstance(retrieval.embedder, OpenAiEmbedder)
