import uuid

import pytest

from pharma_agent.application.corpus.access import CollectionAccess
from pharma_agent.application.corpus.errors import (
    CollectionNotFoundForActor,
    SystemCollectionReadOnly,
)
from pharma_agent.application.errors import ForbiddenRole
from pharma_agent.domain.access.models import Role
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.corpus.models import Collection, Visibility, collection_id_for
from pharma_agent.domain.shared.clock import FixedClock
from tests.account_fakes import START
from tests.collection_fakes import InMemoryCollections
from tests.corpus_memory import InMemoryCorpusRepository
from tests.organization_fakes import actor

ORG = uuid.uuid4()


def world() -> tuple[CollectionAccess, InMemoryCollections]:
    collections = InMemoryCollections(InMemoryCorpusRepository())
    return CollectionAccess(collections, FixedClock(START)), collections


def stored(collections: InMemoryCollections, collection: Collection) -> uuid.UUID:
    collections.corpus.collections[collection.key] = collection
    return collection.id


def org_collection() -> Collection:
    return Collection(
        id=collection_id_for("o-1"),
        key="o-1",
        title="Chung",
        owner_organization_id=ORG,
        visibility=Visibility.ORGANIZATION,
    )


async def test_visible_hides_what_the_actor_cannot_see() -> None:
    access, collections = world()
    collection_id = stored(collections, org_collection())
    member = actor(uuid.uuid4(), {ORG: Role.MEMBER})
    assert (await access.visible(member, collection_id)).key == "o-1"
    with pytest.raises(CollectionNotFoundForActor):
        await access.visible(actor(uuid.uuid4()), collection_id)
    with pytest.raises(CollectionNotFoundForActor):
        await access.visible(member, uuid.uuid4())


async def test_writable_needs_an_editor() -> None:
    access, collections = world()
    collection_id = stored(collections, org_collection())
    editor = actor(uuid.uuid4(), {ORG: Role.EDITOR})
    assert (await access.writable(editor, collection_id)).id == collection_id
    with pytest.raises(ForbiddenRole):
        await access.writable(actor(uuid.uuid4(), {ORG: Role.MEMBER}), collection_id)


async def test_the_system_corpus_is_writable_only_where_superadmins_may() -> None:
    access, collections = world()
    system = stored(
        collections,
        Collection(
            id=collection_id_for("formulary"),
            key="formulary",
            title="Dược thư",
            visibility=Visibility.PUBLIC,
        ),
    )
    admin = actor(uuid.uuid4(), superadmin=True)
    with pytest.raises(SystemCollectionReadOnly):
        await access.writable(admin, system)
    assert (await access.writable(admin, system, system_for_superadmin=True)).is_system
    with pytest.raises(SystemCollectionReadOnly):
        await access.writable(actor(uuid.uuid4()), system, system_for_superadmin=True)


def test_event_names_the_collection_and_its_owner() -> None:
    access, _ = world()
    who = actor(uuid.uuid4(), {ORG: Role.EDITOR})
    event = access.event(
        who, AuditAction.DOCUMENT_CREATED, org_collection(), document="A"
    )
    assert event.action is AuditAction.DOCUMENT_CREATED
    assert event.actor_user_id == who.user_id
    assert event.organization_id == ORG and event.subject_user_id is None
    assert event.collection_id == collection_id_for("o-1")
    assert event.occurred_at == START
    assert event.details == {"title": "Chung", "document": "A"}
