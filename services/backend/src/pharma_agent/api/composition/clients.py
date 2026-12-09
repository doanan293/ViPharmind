"""One factory per external client; each registers its close on the caller's exit stack.

A process builds each client once and shares it: the API container, the corpus CLI and the
diagnostic scripts all open their clients here, so nothing is built twice or left open.
"""

import os
from contextlib import AsyncExitStack

import httpx
from langfuse import get_client
from qdrant_client import AsyncQdrantClient

from pharma_agent.domain.account.ports import EmailSender
from pharma_agent.domain.corpus.ports import Embedder
from pharma_agent.domain.retrieval.ports import Reranker
from pharma_agent.infra.llm.openai_adapter import (
    OpenAiLlmAdapter,
    default_client_factory,
    langfuse_client_factory,
)
from pharma_agent.infra.notifications.email import LogEmailSender, ResendEmailSender
from pharma_agent.infra.observability.langfuse_retrieval import (
    LangfuseTracedReranker,
)
from pharma_agent.infra.openai_client import build_async_openai
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.retrieval.embedder import OpenAiEmbedder
from pharma_agent.infra.retrieval.llama_cpp_reranker import (
    NativeReranker,
    NoopReranker,
)
from pharma_agent.shared.settings import EmailSettings, Settings


def export_langfuse_environment(settings: Settings) -> None:
    """Langfuse's OpenAI integration reads its credentials from the environment."""
    if settings.langfuse.enabled:
        os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.langfuse.public_key or "")
        os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.langfuse.secret_key or "")
        os.environ.setdefault("LANGFUSE_HOST", settings.langfuse.host)


def open_database(
    settings: Settings, stack: AsyncExitStack, *, pool_size: int | None = None
) -> Database:
    """The Postgres engine; `pool_size` replaces the configured pool size."""
    database = Database(
        settings.postgres.dsn,
        pool_size=pool_size if pool_size is not None else settings.postgres.pool_size,
        echo=settings.postgres.echo,
    )
    stack.push_async_callback(database.dispose)
    return database


def open_qdrant(settings: Settings, stack: AsyncExitStack) -> AsyncQdrantClient:
    """The Qdrant client; building it does not connect, so a missing Qdrant only fails calls."""
    client = AsyncQdrantClient(
        url=settings.qdrant.url,
        api_key=settings.qdrant.api_key,
        timeout=int(settings.qdrant.timeout_seconds),
        check_compatibility=settings.qdrant.check_compatibility,
    )
    stack.push_async_callback(client.close)
    return client


def open_embedder(
    settings: Settings, stack: AsyncExitStack, *, traced: bool
) -> Embedder:
    """The embedder over one OpenAI-compatible client.

    `traced` sends its calls to Langfuse. Importing the Langfuse integration instruments
    the OpenAI SDK process-wide, so in the API process one client serves chat queries
    and publishing alike; the corpus CLI passes False so bulk embeddings stay out.
    """
    if traced:
        export_langfuse_environment(settings)
    embedding = settings.retrieval.embedding
    client = build_async_openai(
        api_key=embedding.api_key,
        base_url=embedding.base_url,
        timeout=embedding.timeout_seconds,
        max_retries=embedding.max_retries,
        traced=traced,
    )
    stack.push_async_callback(client.close)
    return OpenAiEmbedder(client, model=embedding.model, dimension=embedding.dimension)


def open_reranker(settings: Settings, stack: AsyncExitStack) -> Reranker:
    """NoopReranker for protocol `none`, else a NativeReranker over its own HTTP client.

    With Langfuse on, each rerank call is recorded as an observation.
    """
    rerank = settings.retrieval.rerank
    if rerank.protocol == "none":
        return NoopReranker()
    headers = {"Authorization": f"Bearer {rerank.api_key}"} if rerank.api_key else None
    http = httpx.AsyncClient(
        base_url=rerank.base_url, timeout=rerank.timeout_seconds, headers=headers
    )
    stack.push_async_callback(http.aclose)
    reranker: Reranker = NativeReranker(
        http, model=rerank.model, max_concurrent=rerank.max_concurrent
    )
    if settings.langfuse.enabled:
        export_langfuse_environment(settings)
        reranker = LangfuseTracedReranker(
            reranker,
            get_client(public_key=settings.langfuse.public_key),
            protocol=rerank.protocol,
            model=rerank.model,
        )
    return reranker


def open_llm(settings: Settings, stack: AsyncExitStack) -> OpenAiLlmAdapter:
    """The LLM adapter; it builds its clients on first use and closes them with `stack`.

    Raises:
        ValueError: When a role has no API key or model.
    """
    export_langfuse_environment(settings)
    adapter = OpenAiLlmAdapter(
        settings.llm,
        client_factory=langfuse_client_factory
        if settings.langfuse.enabled
        else default_client_factory,
    )
    stack.push_async_callback(adapter.aclose)
    return adapter


def open_email_sender(settings: EmailSettings, stack: AsyncExitStack) -> EmailSender:
    """Resend over one HTTP client when the provider is `resend`, otherwise the log sender.

    Raises:
        ValueError: When the provider is `resend` without PHARMA_EMAIL__RESEND_API_KEY.
    """
    if settings.provider != "resend":
        return LogEmailSender()
    if settings.resend_api_key is None:
        raise ValueError("set PHARMA_EMAIL__RESEND_API_KEY")
    http = httpx.AsyncClient(timeout=settings.timeout_seconds)
    stack.push_async_callback(http.aclose)
    return ResendEmailSender(
        api_key=settings.resend_api_key.get_secret_value(),
        sender=settings.sender,
        client=http,
    )
