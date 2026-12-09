import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import override

import pytest
from sqlalchemy import insert, text

from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.corpus.content import ContentService, DocumentInput
from pharma_agent.application.corpus.errors import QuotaExceeded
from pharma_agent.domain.access.models import Actor, Role
from pharma_agent.domain.corpus.models import (
    Collection,
    CollectionOwner,
    Visibility,
    collection_id_for,
)
from pharma_agent.domain.corpus.policy import QuotaPolicy
from pharma_agent.domain.corpus.source import SourceDocument
from pharma_agent.domain.organizations.models import Organization
from pharma_agent.domain.shared.clock import FixedClock
from pharma_agent.domain.shared.transaction import Transaction
from pharma_agent.infra.persistence.postgres.audit_log import PostgresAuditLog
from pharma_agent.infra.persistence.postgres.collection_repository import (
    PostgresCollectionRepository,
)
from pharma_agent.infra.persistence.postgres.corpus_repository import (
    PostgresCorpusRepository,
)
from pharma_agent.infra.persistence.postgres.database import Database
from pharma_agent.infra.persistence.postgres.organization_repository import (
    PostgresOrganizationRepository,
)
from pharma_agent.infra.persistence.postgres.source_repository import (
    PostgresSourceRepository,
)
from pharma_agent.infra.persistence.postgres.tables import UserTable
from pharma_agent.infra.persistence.postgres.transaction import (
    PostgresTransactionFactory,
)
from tests.account_fakes import InMemoryAccounts
from tests.corpus_memory import InMemoryCorpusRepository, InMemoryVectorIndex
from tests.organization_fakes import InMemoryOrganizations

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 11, 9, 0, tzinfo=UTC)


@pytest.fixture
async def database(migrated_dsn: str) -> AsyncIterator[Database]:
    db = Database(migrated_dsn, pool_size=2)
    async with db.engine.begin() as connection:
        await connection.execute(
            text('TRUNCATE "user", organizations, corpus.collections CASCADE')
        )
    yield db
    await db.dispose()


async def add_user(db: Database) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with db.sessions.begin() as session:
        await session.execute(
            insert(UserTable).values(
                id=user_id,
                email=f"{user_id.hex[:8]}@example.com",
                hashed_password="x",
                is_active=True,
                is_superuser=False,
                is_verified=True,
            )
        )
    return user_id


def collection(
    key: str,
    *,
    user: uuid.UUID | None = None,
    org: uuid.UUID | None = None,
    visibility: Visibility = Visibility.PRIVATE,
) -> Collection:
    return Collection(
        id=collection_id_for(key),
        key=key,
        title=key,
        owner_user_id=user,
        owner_organization_id=org,
        visibility=visibility,
    )


async def test_visibility_follows_membership_and_deletion_hides(
    database: Database,
) -> None:
    repo = PostgresCollectionRepository(database.sessions)
    orgs = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    a, b = await add_user(database), await add_user(database)
    org = Organization(uuid.uuid4(), "Org", None, None, NOW, NOW)
    rows = [
        collection("sys", visibility=Visibility.PUBLIC),
        collection("a-private", user=a),
        collection("b-private", user=b),
        collection("org-draft", org=org.id),
        collection("org-shared", org=org.id, visibility=Visibility.ORGANIZATION),
    ]
    async with tx.begin() as t:
        await orgs.create(org, a, t)
        for row in rows:
            await repo.create(row, NOW, t)

    def keys(found: list[Collection]) -> set[str]:
        return {c.key for c in found}

    owner = Actor(a, is_superadmin=False, memberships={org.id: Role.OWNER})
    member = Actor(b, is_superadmin=False, memberships={org.id: Role.MEMBER})
    admin = Actor(uuid.uuid4(), is_superadmin=True, memberships={})
    assert keys(await repo.visible_for(owner)) == {
        "sys",
        "a-private",
        "org-draft",
        "org-shared",
    }
    assert keys(await repo.visible_for(member)) == {"sys", "b-private", "org-shared"}
    assert len(await repo.visible_for(admin)) == 5
    assert await repo.count_owned(CollectionOwner(organization_id=org.id)) == 2
    stored = await repo.get(collection_id_for("org-shared"))
    assert stored is not None and stored.owner_organization_id == org.id
    by_key = await PostgresCorpusRepository(database.sessions).get_collection(
        "org-shared"
    )
    assert by_key is not None and by_key.owner_organization_id == org.id

    async with tx.begin() as t:
        await repo.set_visibility(
            collection_id_for("org-draft"), Visibility.ORGANIZATION, NOW, t
        )
        await repo.rename(collection_id_for("a-private"), "Renamed", NOW, t)
        await repo.mark_deleted(collection_id_for("org-shared"), NOW, t)
    assert keys(await repo.visible_for(member)) == {"sys", "b-private", "org-draft"}
    assert await repo.get(collection_id_for("org-shared")) is None
    renamed = await repo.get(collection_id_for("a-private"))
    assert renamed is not None and renamed.title == "Renamed"


async def test_deleting_an_organization_marks_its_collections_deleted(
    database: Database,
) -> None:
    repo = PostgresCollectionRepository(database.sessions)
    orgs = PostgresOrganizationRepository(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    a = await add_user(database)
    org = Organization(uuid.uuid4(), "Org", None, None, NOW, NOW)
    async with tx.begin() as t:
        await orgs.create(org, a, t)
        await repo.create(collection("o1", org=org.id), NOW, t)
    async with tx.begin() as t:
        await orgs.delete(org.id, t)
    assert await repo.get(collection_id_for("o1")) is None
    assert (
        await repo.visible_for(Actor(uuid.uuid4(), is_superadmin=True, memberships={}))
        == []
    )


class Rendezvous:
    """Holds the first caller until the second arrives, or a short while if none does."""

    def __init__(self) -> None:
        self._arrived = 0
        self._both = asyncio.Event()

    async def wait(self) -> None:
        self._arrived += 1
        if self._arrived == 2:
            self._both.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._both.wait(), 0.5)


class OverlappingCollections(PostgresCollectionRepository):
    """Every insert waits for the other request, so two creates overlap."""

    rendezvous = Rendezvous()

    @override
    async def create(
        self, collection: Collection, now: datetime, tx: Transaction
    ) -> None:
        await self.rendezvous.wait()
        await super().create(collection, now, tx)


class OverlappingSources(PostgresSourceRepository):
    """Every document insert waits for the other request, so two creates overlap."""

    rendezvous = Rendezvous()

    @override
    async def create_document(self, document: SourceDocument, tx: Transaction) -> None:
        await self.rendezvous.wait()
        await super().create_document(document, tx)


def quota_services(
    database: Database, quotas: QuotaPolicy
) -> tuple[CollectionService, ContentService]:
    accounts = InMemoryAccounts()
    organizations = InMemoryOrganizations(accounts)
    collections = OverlappingCollections(database.sessions)
    tx = PostgresTransactionFactory(database.sessions)
    audit = PostgresAuditLog(database.sessions)
    clock = FixedClock(NOW)
    return (
        CollectionService(
            collections=collections,
            organizations=organizations,
            accounts=accounts,
            corpus=InMemoryCorpusRepository(),
            index=InMemoryVectorIndex(),
            audit=audit,
            tx=tx,
            clock=clock,
            quotas=quotas,
        ),
        ContentService(
            collections=collections,
            sources=OverlappingSources(database.sessions),
            organizations=organizations,
            accounts=accounts,
            audit=audit,
            tx=tx,
            clock=clock,
            quotas=quotas,
        ),
    )


async def test_concurrent_creates_at_quota_minus_one_create_exactly_one(
    database: Database,
) -> None:
    OverlappingCollections.rendezvous = Rendezvous()
    user = await add_user(database)
    me = Actor(user, is_superadmin=False, memberships={})
    collections, _ = quota_services(database, QuotaPolicy(user_collections=1))

    results = await asyncio.gather(
        collections.create(me, title="a", owner_organization_id=None),
        collections.create(me, title="b", owner_organization_id=None),
        return_exceptions=True,
    )

    assert sum(isinstance(r, QuotaExceeded) for r in results) == 1
    repo = PostgresCollectionRepository(database.sessions)
    assert await repo.count_owned(CollectionOwner(user_id=user)) == 1


async def test_concurrent_documents_at_quota_minus_one_create_exactly_one(
    database: Database,
) -> None:
    OverlappingCollections.rendezvous = Rendezvous()
    OverlappingSources.rendezvous = Rendezvous()
    user = await add_user(database)
    me = Actor(user, is_superadmin=False, memberships={})
    collections, content = quota_services(
        database, QuotaPolicy(documents_per_collection=1)
    )
    created = await collections.create(me, title="a", owner_organization_id=None)

    results = await asyncio.gather(
        content.create_document(me, created.id, DocumentInput(title="A", markdown="a")),
        content.create_document(me, created.id, DocumentInput(title="B", markdown="b")),
        return_exceptions=True,
    )

    assert sum(isinstance(r, QuotaExceeded) for r in results) == 1
    sources = PostgresSourceRepository(database.sessions)
    assert await sources.count_documents(created.id) == 1
