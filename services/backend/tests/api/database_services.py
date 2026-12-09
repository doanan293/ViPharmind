"""The container services every API process builds over the database, for test containers."""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.corpus.content import ContentService
from pharma_agent.domain.account.ports import EmailSender
from pharma_agent.domain.corpus.ports import VectorIndex
from pharma_agent.domain.shared.clock import SystemClock
from pharma_agent.shared.settings import Settings
from tests.corpus_memory import InMemoryVectorIndex
from tests.fakes import FakeEmbedder


@dataclass(frozen=True)
class DatabaseServices:
    """Organization, collection, content, publishing and maintenance services."""

    organizations: OrganizationServices
    collections: CollectionService
    content: ContentService
    publishing: Publishing
    maintenance: Maintenance


def build_database_services(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    *,
    email: EmailSender,
    index: VectorIndex | None = None,
) -> DatabaseServices:
    """Build the services over `sessions`; `index` defaults to an in-memory one.

    A harness without a database passes an unbound session factory: the services
    exist, and only a request that reaches them fails.
    """
    clock = SystemClock()
    vectors = index if index is not None else InMemoryVectorIndex()
    collections = build_collection_service(
        settings, sessions, index=vectors, clock=clock
    )
    return DatabaseServices(
        organizations=build_organization_services(
            settings, sessions, clock=clock, email=email
        ),
        collections=collections,
        content=build_content_service(settings, sessions, clock=clock),
        publishing=build_publishing(
            settings, sessions, index=vectors, embedder=FakeEmbedder(), clock=clock
        ),
        maintenance=Maintenance(
            conninfo=settings.postgres.conninfo,
            session_lifetime_seconds=settings.auth.session_lifetime_seconds,
            collections=collections,
        ),
    )
