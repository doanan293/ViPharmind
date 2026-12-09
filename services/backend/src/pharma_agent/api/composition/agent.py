"""The only module that knows concrete adapters: the retrieval stack, TurnDeps and the runner."""

from contextlib import AsyncExitStack
from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient

from pharma_agent.api.composition.clients import (
    open_database,
    open_embedder,
    open_llm,
    open_qdrant,
    open_reranker,
)
from pharma_agent.application.chat.context import TurnDeps
from pharma_agent.application.chat.graph import build_chat_graph
from pharma_agent.application.chat.runner import ChatTurnRunner
from pharma_agent.domain.corpus.ports import Embedder
from pharma_agent.domain.guardrail.service import GuardrailService
from pharma_agent.domain.llm.port import LlmPort
from pharma_agent.domain.observability.tracing import TurnTracer
from pharma_agent.domain.retrieval.ports import CorpusReader, Reranker
from pharma_agent.domain.retrieval.service import RetrievalConfig, RetrievalService
from pharma_agent.domain.shared.clock import SystemClock
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.retrieval.postgres_corpus import PostgresCorpusReader
from pharma_agent.infra.retrieval.qdrant_adapter import QdrantHybridRetriever
from pharma_agent.shared.settings import Settings


@dataclass
class RetrievalStack:
    """Retrieval over Postgres (schema `corpus`) and Qdrant; its clients close with the stack."""

    service: RetrievalService
    retriever: QdrantHybridRetriever
    embedder: Embedder
    reranker: Reranker
    reader: CorpusReader


@dataclass
class Application:
    """The chat agent: its turn dependencies, runner and the retrieval behind them."""

    settings: Settings
    deps: TurnDeps
    runner: ChatTurnRunner
    retrieval: RetrievalStack


def build_retrieval_service(
    settings: Settings,
    stack: AsyncExitStack,
    *,
    database: Database | None = None,
    qdrant: AsyncQdrantClient | None = None,
    embedder: Embedder | None = None,
) -> RetrievalStack:
    """Build retrieval from settings; clients it opens close with `stack`.

    `database`, `qdrant` and `embedder` reuse clients the caller already opened (the API
    container shares them with publishing; end-to-end tests inject a fake embedder).
    """
    retrieval_settings = settings.retrieval
    db = database if database is not None else open_database(settings, stack)
    client = qdrant if qdrant is not None else open_qdrant(settings, stack)
    query_embedder = (
        embedder
        if embedder is not None
        else open_embedder(settings, stack, traced=settings.langfuse.enabled)
    )
    reader = PostgresCorpusReader(db.sessions)
    retriever = QdrantHybridRetriever(
        client,
        query_embedder,
        reader,
        collection=retrieval_settings.qdrant_collection,
        scope=retrieval_settings.collections,
        prefetch_k=retrieval_settings.prefetch_k,
        rrf_k=retrieval_settings.rrf_k,
        max_concurrent=retrieval_settings.max_concurrent_searches,
    )
    reranker = open_reranker(settings, stack)
    service = RetrievalService(
        retriever,
        reranker,
        RetrievalConfig(
            candidate_k=retrieval_settings.candidate_k,
            rerank_top_n=retrieval_settings.rerank.top_n,
            rerank_candidates=retrieval_settings.rerank.max_candidates,
        ),
    )
    return RetrievalStack(
        service=service,
        retriever=retriever,
        embedder=query_embedder,
        reranker=reranker,
        reader=reader,
    )


def build_application(
    settings: Settings,
    stack: AsyncExitStack,
    *,
    tracer: TurnTracer | None = None,
    database: Database | None = None,
    qdrant: AsyncQdrantClient | None = None,
    llm: LlmPort | None = None,
    embedder: Embedder | None = None,
) -> Application:
    """Build the chat application from settings; clients it opens close with `stack`.

    `llm` and `embedder` replace the OpenAI-compatible adapters built from settings;
    `database` and `qdrant` reuse clients the caller opened.

    Raises:
        ValueError: When no `llm` is given and a role has no API key or model.
    """
    llm_port: LlmPort = llm if llm is not None else open_llm(settings, stack)
    retrieval = build_retrieval_service(
        settings, stack, database=database, qdrant=qdrant, embedder=embedder
    )
    deps = TurnDeps(
        llm=llm_port,
        guardrail=GuardrailService(llm_port),
        retrieval=retrieval.service,
        clock=SystemClock(),
    )
    runner = ChatTurnRunner(
        build_chat_graph(),
        deps,
        settings.budget,
        tracer=tracer,
    )
    return Application(settings=settings, deps=deps, runner=runner, retrieval=retrieval)
