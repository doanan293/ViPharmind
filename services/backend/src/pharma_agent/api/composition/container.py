"""Owns every long-lived resource of the HTTP service and wires application services."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import (
    AbstractAsyncContextManager,
    AsyncExitStack,
    asynccontextmanager,
)
from dataclasses import dataclass, field

from qdrant_client import AsyncQdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharma_agent.api.composition.accounts import build_account_service
from pharma_agent.api.composition.agent import build_application
from pharma_agent.api.composition.clients import (
    open_database,
    open_email_sender,
    open_embedder,
    open_qdrant,
)
from pharma_agent.api.composition.collections import (
    build_collection_service,
    build_content_service,
)
from pharma_agent.api.composition.health import (
    HealthCheck,
    HealthMonitor,
    corpus_check,
)
from pharma_agent.api.composition.organizations import (
    OrganizationServices,
    build_organization_services,
)
from pharma_agent.api.composition.publishing import Publishing, build_publishing
from pharma_agent.api.composition.upkeep import build_maintenance
from pharma_agent.application.access.scope_resolver import CollectionScopeResolver
from pharma_agent.application.account.service import AccountService
from pharma_agent.application.chat.service import ChatService, MemoryPolicy
from pharma_agent.application.conversation.service import ConversationService
from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.corpus.content import ContentService
from pharma_agent.application.feedback.service import FeedbackService
from pharma_agent.application.maintenance.service import Maintenance
from pharma_agent.application.memory.summarize import SummarizeConversation
from pharma_agent.domain.account.ports import EmailSender, SmsSender
from pharma_agent.domain.corpus.ports import Embedder
from pharma_agent.domain.llm.port import LlmPort
from pharma_agent.domain.observability.tracing import NullTracing, Tracing
from pharma_agent.domain.shared.clock import SystemClock
from pharma_agent.infra.jobs.inprocess import InProcessDispatcher
from pharma_agent.infra.observability.langfuse_tracing import LangfuseTracing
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
from pharma_agent.infra.retrieval.qdrant_index import QdrantVectorIndex
from pharma_agent.shared.settings import MAX_CONCURRENT_HASHES, Settings

logger = logging.getLogger(__name__)

CORPUS_NOT_READY = "CORPUS_NOT_READY"
# How long shutdown waits for in-process publish jobs before cancelling them.
JOB_DRAIN_TIMEOUT_SECONDS = 30.0


@dataclass
class Container:
    """The application services and health checks the HTTP service uses.

    A service left as None is disabled by configuration (no OTP secret, no LLM).
    """

    sessions: async_sessionmaker[AsyncSession]
    conversations: ConversationService
    organizations: OrganizationServices
    collections: CollectionService
    content: ContentService
    publishing: Publishing
    maintenance: Maintenance
    feedback: FeedbackService
    account: AccountService | None = None
    chat: ChatService | None = None
    summarizer: SummarizeConversation | None = None
    health_checks: dict[str, HealthCheck] = field(default_factory=dict)
    # Reason code /health reports when the named check fails.
    health_reasons: dict[str, str] = field(default_factory=dict)
    # One gate for every Argon2 hash or check: the account service and fastapi-users.
    password_gate: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(MAX_CONCURRENT_HASHES)
    )
    # Runs `health_checks` for /health with a timeout each and a short cache.
    health: HealthMonitor = field(init=False)

    def __post_init__(self) -> None:
        """Watch `health_checks`, including checks added after construction."""
        self.health = HealthMonitor(self.health_checks)


ContainerFactory = Callable[[Settings], AbstractAsyncContextManager[Container]]


@dataclass(frozen=True)
class _Shared:
    """The clients one API process opens once and every service shares."""

    database: Database
    qdrant: AsyncQdrantClient
    embedder: Embedder
    email: EmailSender
    clock: SystemClock
    tracing: Tracing


def _open_shared(
    settings: Settings,
    stack: AsyncExitStack,
    *,
    embedder: Embedder | None,
    email_sender: EmailSender | None,
) -> _Shared:
    tracing: Tracing = NullTracing()
    if settings.langfuse.enabled:
        langfuse = LangfuseTracing.from_settings(settings.langfuse)
        stack.callback(langfuse.shutdown)
        tracing = langfuse
    return _Shared(
        database=open_database(settings, stack),
        qdrant=open_qdrant(settings, stack),
        embedder=embedder
        if embedder is not None
        else open_embedder(settings, stack, traced=settings.langfuse.enabled),
        email=email_sender
        if email_sender is not None
        else open_email_sender(settings.email, stack),
        clock=SystemClock(),
        tracing=tracing,
    )


def _vector_index(settings: Settings, shared: _Shared) -> QdrantVectorIndex:
    return QdrantVectorIndex(
        shared.qdrant,
        model=shared.embedder.model,
        dimension=shared.embedder.dimension,
        alias=settings.retrieval.qdrant_collection,
        on_disk_vectors=settings.qdrant.on_disk_vectors,
    )


def _build_container(
    settings: Settings,
    shared: _Shared,
    stack: AsyncExitStack,
    *,
    sms_sender: SmsSender | None,
    job_drain_timeout_seconds: float,
) -> Container:
    sessions, clock = shared.database.sessions, shared.clock
    repository = PostgresConversationRepository(sessions)
    feedback_repository = PostgresFeedbackRepository(sessions)
    index = _vector_index(settings, shared)
    collections = build_collection_service(settings, sessions, index=index, clock=clock)
    publishing = build_publishing(
        settings, sessions, index=index, embedder=shared.embedder, clock=clock
    )
    if isinstance(publishing.dispatcher, InProcessDispatcher):
        # Pushed after the clients, so it runs before they close: jobs finish (or are
        # cancelled) while their clients still work.
        stack.push_async_callback(
            publishing.dispatcher.drain, cancel_after=job_drain_timeout_seconds
        )
    container = Container(
        sessions=sessions,
        conversations=ConversationService(
            repository,
            clock,
            feedback=feedback_repository,
            citations=PostgresCitationReader(sessions),
        ),
        organizations=build_organization_services(
            settings, sessions, clock=clock, email=shared.email
        ),
        collections=collections,
        content=build_content_service(settings, sessions, clock=clock),
        publishing=publishing,
        maintenance=build_maintenance(settings, sessions, collections=collections),
        feedback=FeedbackService(
            repository, feedback_repository, shared.tracing, clock
        ),
        health_checks={"postgres": shared.database.ping},
        password_gate=asyncio.Semaphore(settings.auth.max_concurrent_hashes),
    )
    if settings.auth.otp_secret is None:
        logger.warning("PHARMA_AUTH__OTP_SECRET is not set: account flows are disabled")
    else:
        container.account = build_account_service(
            settings,
            sessions,
            clock=clock,
            password_gate=container.password_gate,
            email=shared.email,
            sms=sms_sender,
        )
    return container


def _add_chat(
    container: Container,
    settings: Settings,
    shared: _Shared,
    stack: AsyncExitStack,
    *,
    llm: LlmPort | None,
) -> None:
    agent = build_application(
        settings,
        stack,
        tracer=shared.tracing,
        database=shared.database,
        qdrant=shared.qdrant,
        llm=llm,
        embedder=shared.embedder,
    )
    repository = PostgresConversationRepository(shared.database.sessions)
    container.chat = ChatService(
        agent.runner,
        repository,
        shared.clock,
        MemoryPolicy(
            context_turns=settings.memory.context_turns,
            context_chars=settings.memory.context_chars,
        ),
        scopes=CollectionScopeResolver(
            container.organizations.actors,
            PostgresCollectionRepository(shared.database.sessions),
        ),
    )
    container.summarizer = SummarizeConversation(
        agent.deps.llm,
        repository,
        shared.clock,
        every=settings.memory.summary_every_turns,
        max_chars=settings.memory.summary_max_chars,
    )
    container.health_checks["corpus"] = corpus_check(
        agent.retrieval.retriever,
        _vector_index(settings, shared),
        embedding_model=settings.retrieval.embedding.model,
        dimension=settings.retrieval.embedding.dimension,
    )
    container.health_reasons["corpus"] = CORPUS_NOT_READY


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
    """Open every long-lived resource; the arguments replace the settings-built adapters.

    Each external client is built once and shared, and every one closes when the
    context exits. On close, in-process publish jobs get `job_drain_timeout_seconds`
    to finish before they are cancelled.
    """
    async with AsyncExitStack() as stack:
        shared = _open_shared(
            settings, stack, embedder=embedder, email_sender=email_sender
        )
        container = _build_container(
            settings,
            shared,
            stack,
            sms_sender=sms_sender,
            job_drain_timeout_seconds=job_drain_timeout_seconds,
        )
        if settings.llm.configured or llm is not None:
            _add_chat(container, settings, shared, stack, llm=llm)
        yield container
