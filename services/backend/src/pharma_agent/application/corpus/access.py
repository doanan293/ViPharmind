"""Who may see and change a collection, and the audit event of a change to it."""

import uuid

from pharma_agent.application.corpus.errors import (
    CollectionNotFoundForActor,
    SystemCollectionReadOnly,
)
from pharma_agent.application.errors import ForbiddenRole
from pharma_agent.domain.access import policy
from pharma_agent.domain.access.models import Actor
from pharma_agent.domain.audit.models import AuditAction, AuditEvent, new_event
from pharma_agent.domain.corpus.models import Collection
from pharma_agent.domain.corpus.ports import CollectionRepository
from pharma_agent.domain.shared.clock import Clock


class CollectionAccess:
    """Loads a collection for an actor and checks what the actor may do with it."""

    def __init__(self, collections: CollectionRepository, clock: Clock) -> None:
        """Read collections from `collections`; events are stamped by `clock`."""
        self._collections = collections
        self._clock = clock

    async def visible(self, actor: Actor, collection_id: uuid.UUID) -> Collection:
        """The live collection, if the actor may see it.

        Raises:
            CollectionNotFoundForActor: If it is missing, deleted or hidden from the actor.
        """
        collection = await self._collections.get(collection_id)
        if collection is None or not policy.can_view_collection(actor, collection):
            raise CollectionNotFoundForActor(str(collection_id))
        return collection

    async def writable(
        self,
        actor: Actor,
        collection_id: uuid.UUID,
        *,
        system_for_superadmin: bool = False,
    ) -> Collection:
        """The collection, if the actor may change it.

        The system corpus comes from bundle imports and is never authored; with
        `system_for_superadmin`, superadmins may still change its settings.

        Raises:
            CollectionNotFoundForActor: If it is missing, deleted or hidden from the actor.
            SystemCollectionReadOnly: If it is the system corpus and the change is not allowed.
            ForbiddenRole: If the actor's role cannot change it.
        """
        collection = await self.visible(actor, collection_id)
        if collection.is_system and not (system_for_superadmin and actor.is_superadmin):
            raise SystemCollectionReadOnly("the system corpus is imported, not written")
        if not policy.can_edit_collection(actor, collection):
            raise ForbiddenRole("your role cannot change this collection")
        return collection

    def event(
        self,
        actor: Actor,
        action: AuditAction,
        collection: Collection,
        **details: object,
    ) -> AuditEvent:
        """The audit event of `actor` doing `action` to `collection`, stamped now."""
        return new_event(
            actor,
            action,
            self._clock.now(),
            organization_id=collection.owner_organization_id,
            subject_user_id=collection.owner_user_id,
            collection_id=collection.id,
            title=collection.title,
            **details,
        )
