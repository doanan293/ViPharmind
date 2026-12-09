"""Owns every long-lived resource of the HTTP service and wires application services."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import (
    AbstractAsyncContextManager,
    AsyncExitStack,
    asynccontextmanager,
)
from dataclasses import dataclass, field

from qdrant_client import AsyncQdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.api.composition.accounts import build_account_service
from pharma_agent.api.composition.agent import Application, build_application
from pharma_agent.api.composition.collections import (
    build_collection_service,
    build_content_service,
)
from pharma_agent.api.composition.maintenance import Maintenance
from pharma_agent.api.composition.organizations import (
    OrganizationServices,
    build_organization_services,
)
from pharma_agent.api.composition.publishing import Publishing, build_publishing
from pharma_agent.application.access.scope_resolver import CollectionScopeResolver
from pharma_agent.application.account.service import AccountService
from pharma_agent.application.chat.service import ChatService, MemoryPolicy
from pharma_agent.application.conversation.service import ConversationService
from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.corpus.content import ContentService
from pharma_agent.application.feedback.service import FeedbackService
from pharma_agent.application.memory.summarize import SummarizeConversation
from pharma_agent.domain.account.ports import EmailSender, SmsSender
from pharma_agent.domain.corpus.ports import Embedder
from pharma_agent.domain.llm.port import LlmPort
from pharma_agent.domain.observability.tracing import NullTracing, Tracing
from pharma_agent.domain.retrieval.ports import RetrievalError
from pharma_agent.domain.shared.clock import SystemClock
from pharma_agent.infra.jobs.inprocess import InProcessDispatcher
from pharma_agent.infra.observability.langfuse_tracing import LangfuseTracing
from pharma_agent.infra.openai_client import build_async_openai
from pharma_agent.infra.persistence.postgres.citation_reader import (
    PostgresCitationReader,
)
from pharma_agent.infra.persistence.postgres.collection_repository import (
    PostgresCollectionRepository,
)
from pharma_agent.infra.persistence.postgres.conversation_repository import (
    PostgresConversationRepository,
)
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.persistence.postgres.feedback_repository import (
    PostgresFeedbackRepository,
)
from pharma_agent.infra.retrieval.qdrant_adapter import OpenAiEmbedder
from pharma_agent.infra.retrieval.qdrant_index import QdrantVectorIndex
from pharma_agent.shared.settings import MAX_CONCURRENT_HASHES, Settings

logger = logging.getLogger(__name__)

HealthCheck = Callable[[], Awaitable[bool]]

CORPUS_NOT_READY = "CORPUS_NOT_READY"
# How long shutdown waits for in-process publish jobs before cancelling them.
JOB_DRAIN_TIMEOUT_SECONDS = 30.0


@dataclass
class Container:
    """The application services and health checks the HTTP service uses.

    A service left as None is disabled by configuration (no OTP secret, no LLM).
    """

    sessions: async_sessionmaker[AsyncSession] | None
    conversations: ConversationService
    account: AccountService | None = None
    organizations: OrganizationServices | None = None
    collections: CollectionService | None = None
    content: ContentService | None = None
    publishing: Publishing | None = None
    maintenance: Maintenance | None = None
    chat: ChatService | None = None
    summarizer: SummarizeConversation | None = None
    feedback: FeedbackService | None = None
    health_checks: dict[str, HealthCheck] = field(default_factory=dict)
    # Reason code /health reports when the named check fails.
    health_reasons: dict[str, str] = field(default_factory=dict)
    # One gate for every Argon2 hash or check: the account service and fastapi-users.
    password_gate: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(MAX_CONCURRENT_HASHES)
    )


ContainerFactory = Callable[[Settings], AbstractAsyncContextManager[Container]]


def _corpus_check(agent: Application, settings: Settings) -> HealthCheck:
    async def check() -> bool:
        try:
            await agent.retrieval.retriever.verify_corpus(
                embedding_model=settings.retrieval.embedding.model,
                dimension=settings.retrieval.embedding.dimension,
            )
        except RetrievalError as exc:
            logger.warning("corpus not ready: %s", exc)
            return False
        return True

    return check


def _corpus_embedder(settings: Settings, stack: AsyncExitStack) -> Embedder:
    """The embedder publishing uses; its client closes with `stack`."""
    embedding = settings.retrieval.embedding
    # Publishing embeds documents, not chat turns, so this client does not ask for
    # tracing. With Langfuse on, the chat side instruments the OpenAI SDK process-wide,
    # so these calls are recorded too.
    embed_client = build_async_openai(
        api_key=embedding.api_key,
        base_url=embedding.base_url,
        timeout=embedding.timeout_seconds,
        max_retries=embedding.max_retries,
        traced=False,
    )
    stack.push_async_callback(embed_client.close)
    return OpenAiEmbedder(
        embed_client, model=embedding.model, dimension=embedding.dimension
    )


@asynccontextmanager
async def open_container(
    settings: Settings,
    *,
    llm: LlmPort | None = None,
    embedder: Embedder | None = None,
    email_sender: EmailSender | None = None,
    sms_sender: SmsSender | None = None,
    job_drain_timeout_seconds: float = JOB_DRAIN_TIMEOUT_SECONDS,
) -> AsyncGenerator[Container]:
    """Open every long-lived resource; `llm` and `embedder` replace the settings-built adapters.

    On close, in-process publish jobs get `job_drain_timeout_seconds` to finish before
    they are cancelled.
    """
    database = Database(
        settings.postgres.dsn,
        pool_size=settings.postgres.pool_size,
        echo=settings.postgres.echo,
    )
    clock = SystemClock()
    repository = PostgresConversationRepository(database.sessions)
    tracing: Tracing = (
        LangfuseTracing.from_settings(settings.langfuse)
        if settings.langfuse.enabled
        else NullTracing()
    )
    feedback_repository = PostgresFeedbackRepository(database.sessions)
    organization_services = build_organization_services(
        settings, database.sessions, clock=clock, email=email_sender
    )
    container = Container(
        sessions=database.sessions,
        conversations=ConversationService(
            repository,
            clock,
            feedback=feedback_repository,
            citations=PostgresCitationReader(database.sessions),
        ),
        feedback=FeedbackService(repository, feedback_repository, tracing, clock),
        health_checks={"postgres": database.ping},
        organizations=organization_services,
        content=build_content_service(settings, database.sessions, clock=clock),
        password_gate=asyncio.Semaphore(settings.auth.max_concurrent_hashes),
    )
    if settings.auth.otp_secret is None:
        logger.warning("PHARMA_AUTH__OTP_SECRET is not set: account flows are disabled")
    else:
        container.account = build_account_service(
            settings,
            database.sessions,
            clock=clock,
            password_gate=container.password_gate,
            email=email_sender,
            sms=sms_sender,
        )
    try:
        async with AsyncExitStack() as stack:
            if isinstance(tracing, LangfuseTracing):
                stack.callback(tracing.shutdown)
            # Deleting a collection removes its Qdrant points; creating the client
            # does not connect, so a missing Qdrant only fails those calls.
            qdrant = AsyncQdrantClient(
                url=settings.qdrant.url,
                api_key=settings.qdrant.api_key,
                timeout=int(settings.qdrant.timeout_seconds),
                check_compatibility=False,
            )
            stack.push_async_callback(qdrant.close)
            corpus_embedder = embedder or _corpus_embedder(settings, stack)
            index = QdrantVectorIndex(
                qdrant,
                model=corpus_embedder.model,
                dimension=corpus_embedder.dimension,
                alias=settings.retrieval.qdrant_collection,
                on_disk_vectors=settings.qdrant.on_disk_vectors,
            )
            container.collections = build_collection_service(
                settings, database.sessions, index=index, clock=clock
            )
            container.maintenance = Maintenance(
                conninfo=settings.postgres.conninfo,
                session_lifetime_seconds=settings.auth.session_lifetime_seconds,
                collections=container.collections,
            )
            container.publishing = build_publishing(
                settings,
                database.sessions,
                index=index,
                embedder=corpus_embedder,
                clock=clock,
            )
            dispatcher = container.publishing.dispatcher
            if isinstance(dispatcher, InProcessDispatcher):
                # Pushed after the Qdrant and embedding clients, so it runs before they
                # close: jobs finish (or are cancelled) while their clients still work.
                stack.push_async_callback(
                    dispatcher.drain, cancel_after=job_drain_timeout_seconds
                )
            if settings.llm.configured or llm is not None:
                agent = build_application(
                    settings,
                    tracer=tracing,
                    database=database,
                    llm=llm,
                    embedder=embedder,
                )
                stack.push_async_callback(agent.aclose)
                container.chat = ChatService(
                    agent.runner,
                    repository,
                    clock,
                    MemoryPolicy(
                        context_turns=settings.memory.context_turns,
                        context_chars=settings.memory.context_chars,
                    ),
                    scopes=CollectionScopeResolver(
                        organization_services.actors,
                        PostgresCollectionRepository(database.sessions),
                    ),
                )
                container.summarizer = SummarizeConversation(
                    agent.deps.llm,
                    repository,
                    clock,
                    every=settings.memory.summary_every_turns,
                    max_chars=settings.memory.summary_max_chars,
                )
                container.health_checks["corpus"] = _corpus_check(agent, settings)
                container.health_reasons["corpus"] = CORPUS_NOT_READY
            yield container
    finally:
        await database.dispose()
