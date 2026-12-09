"""Collections as owned, visible things: create, rename, share, delete (spec §3, §4.6)."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from pydantic import BaseModel

from pharma_agent.application.corpus.access import CollectionAccess
from pharma_agent.application.corpus.errors import (
    QuotaExceeded,
    SystemCollectionReadOnly,
)
from pharma_agent.application.errors import (
    ForbiddenRole,
    InvalidInput,
    OrganizationNotFound,
)
from pharma_agent.domain.access import policy
from pharma_agent.domain.access.models import Actor, Role
from pharma_agent.domain.account.ports import AccountRepository
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.audit.ports import AuditLog
from pharma_agent.domain.corpus.models import (
    Collection,
    CollectionOwner,
    Release,
    Visibility,
    collection_id_for,
)
from pharma_agent.domain.corpus.ports import (
    CollectionRepository,
    CorpusRepository,
    VectorIndex,
)
from pharma_agent.domain.corpus.source import SourceRepository
from pharma_agent.domain.organizations.ports import OrganizationRepository
from pharma_agent.domain.shared.clock import Clock
from pharma_agent.domain.shared.transaction import TransactionFactory

TITLE_MAX_LENGTH = 200


__all__ = ["Visibility"]


@dataclass(frozen=True)
class QuotaPolicy:
    """Defaults of spec §2; users and organizations may carry their own overrides."""

    document_chars: int = 200_000
    documents_per_collection: int = 100
    user_text_bytes: int = 1_000_000
    user_collections: int = 5
    org_text_bytes: int = 5_000_000
    org_collections: int = 20


async def owner_limits(
    owner: CollectionOwner,
    *,
    organizations: OrganizationRepository,
    accounts: AccountRepository,
    quotas: QuotaPolicy,
) -> tuple[int, int]:
    """(text characters, collections) for the owner, its overrides first."""
    if owner.organization_id is not None:
        organization = await organizations.get(owner.organization_id)
        text = organization.text_quota_bytes if organization else None
        count = organization.collection_quota if organization else None
        return (
            text if text is not None else quotas.org_text_bytes,
            count if count is not None else quotas.org_collections,
        )
    user = None if owner.user_id is None else await accounts.get(owner.user_id)
    text = None if user is None else user.text_quota_bytes
    count = None if user is None else user.collection_quota
    return (
        text if text is not None else quotas.user_text_bytes,
        count if count is not None else quotas.user_collections,
    )


class CollectionView(BaseModel):
    id: uuid.UUID
    key: str
    title: str
    visibility: Visibility
    owner_user_id: uuid.UUID | None
    owner_organization_id: uuid.UUID | None
    owner_name: str
    is_system: bool
    can_edit: bool
    can_set_public: bool
    current_release_id: uuid.UUID | None
    current_release_number: int | None


class CollectionStats(BaseModel):
    """What the superadmin console shows per collection: size in Postgres and Qdrant."""

    collection: CollectionView
    documents: int
    qdrant_points: int


class OrganizationCollections(BaseModel):
    organization_id: uuid.UUID
    name: str
    role: Role | None
    items: list[CollectionView]


class CollectionGroups(BaseModel):
    public: list[CollectionView]
    organizations: list[OrganizationCollections]
    mine: list[CollectionView]
    # Only superadmins see collections that are neither public, theirs nor their orgs'.
    others: list[CollectionView]


class QuotaUsage(BaseModel):
    text_used: int
    text_limit: int
    collections_used: int
    collections_limit: int


class CollectionService:
    def __init__(
        self,
        *,
        collections: CollectionRepository,
        organizations: OrganizationRepository,
        accounts: AccountRepository,
        corpus: CorpusRepository,
        index: VectorIndex,
        audit: AuditLog,
        tx: TransactionFactory,
        clock: Clock,
        quotas: QuotaPolicy,
        sources: SourceRepository | None = None,
    ) -> None:
        self._sources = sources
        self._collections = collections
        self._organizations = organizations
        self._accounts = accounts
        self._corpus = corpus
        self._index = index
        self._audit = audit
        self._tx = tx
        self._clock = clock
        self._quotas = quotas
        self._access = CollectionAccess(collections, clock)

    # Views -------------------------------------------------------------------------

    async def _views(
        self, actor: Actor, collections: list[Collection]
    ) -> list[CollectionView]:
        """Views of `collections`; releases and owner names are read once for all."""
        releases = await self._corpus.get_releases(
            [c.current_release_id for c in collections if c.current_release_id]
        )
        names = await self._collections.organization_names(
            sorted(
                {
                    c.owner_organization_id
                    for c in collections
                    if c.owner_organization_id
                }
            )
        )
        return [
            self._view(actor, collection, releases, names) for collection in collections
        ]

    @staticmethod
    def _view(
        actor: Actor,
        collection: Collection,
        releases: dict[uuid.UUID, Release],
        names: dict[uuid.UUID, str],
    ) -> CollectionView:
        release = (
            None
            if collection.current_release_id is None
            else releases.get(collection.current_release_id)
        )
        owner = collection.owner_organization_id
        return CollectionView(
            id=collection.id,
            key=collection.key,
            title=collection.title,
            visibility=collection.visibility,
            owner_user_id=collection.owner_user_id,
            owner_organization_id=owner,
            owner_name="" if owner is None else names.get(owner, ""),
            is_system=collection.is_system,
            can_edit=policy.can_edit_collection(actor, collection),
            can_set_public=policy.can_set_visibility(
                actor, collection, Visibility.PUBLIC
            ),
            current_release_id=collection.current_release_id,
            current_release_number=None if release is None else release.number,
        )

    async def visible(self, actor: Actor) -> CollectionGroups:
        """The collections the actor may see, grouped as the sources page shows them."""
        collections = await self._collections.visible_for(actor)
        views = await self._views(actor, collections)
        public: list[CollectionView] = []
        mine: list[CollectionView] = []
        others: list[CollectionView] = []
        by_org: dict[uuid.UUID, list[CollectionView]] = {}
        for collection, view in zip(collections, views, strict=True):
            if collection.visibility is Visibility.PUBLIC:
                public.append(view)
            elif collection.owner_user_id == actor.user_id:
                mine.append(view)
            elif (
                collection.owner_organization_id is not None
                and actor.role_in(collection.owner_organization_id) is not None
            ):
                by_org.setdefault(collection.owner_organization_id, []).append(view)
            else:
                others.append(view)
        organizations = sorted(
            (
                OrganizationCollections(
                    organization_id=organization_id,
                    # Every view of the group names its owner, read with the others.
                    name=items[0].owner_name,
                    role=actor.role_in(organization_id),
                    items=items,
                )
                for organization_id, items in by_org.items()
            ),
            key=lambda group: (group.name, group.organization_id),
        )
        return CollectionGroups(
            public=public, organizations=organizations, mine=mine, others=others
        )

    async def overview(self, actor: Actor) -> list[CollectionStats]:
        """Every live collection with its size; Qdrant is the first free tier to fill."""
        if not actor.is_superadmin:
            raise ForbiddenRole("only superadmins see the overview")
        collections = await self._collections.visible_for(actor)
        views = await self._views(actor, collections)
        documents = (
            {}
            if self._sources is None
            else await self._sources.count_documents_many([c.id for c in collections])
        )
        stats = []
        for collection, view in zip(collections, views, strict=True):
            # Qdrant counts one filter per request; there is no batch count.
            points = (
                0
                if collection.current_release_id is None
                else await self._index.count_release(collection.current_release_id)
            )
            stats.append(
                CollectionStats(
                    collection=view,
                    documents=documents.get(collection.id, 0),
                    qdrant_points=points,
                )
            )
        return stats

    async def get(self, actor: Actor, collection_id: uuid.UUID) -> CollectionView:
        """The collection's view, if the actor may see it.

        Raises:
            CollectionNotFoundForActor: If it is missing or hidden from the actor.
        """
        collection = await self._access.visible(actor, collection_id)
        [view] = await self._views(actor, [collection])
        return view

    # Quotas --------------------------------------------------------------------------

    async def _limits(self, owner: CollectionOwner) -> tuple[int, int]:
        return await owner_limits(
            owner,
            organizations=self._organizations,
            accounts=self._accounts,
            quotas=self._quotas,
        )

    def _owner_for(
        self, actor: Actor, owner_organization_id: uuid.UUID | None
    ) -> CollectionOwner:
        if owner_organization_id is None:
            return CollectionOwner(user_id=actor.user_id)
        if not policy.can_view_organization(actor, owner_organization_id):
            raise OrganizationNotFound(str(owner_organization_id))
        return CollectionOwner(organization_id=owner_organization_id)

    async def quota(
        self, actor: Actor, *, owner_organization_id: uuid.UUID | None
    ) -> QuotaUsage:
        owner = self._owner_for(actor, owner_organization_id)
        text_limit, count_limit = await self._limits(owner)
        return QuotaUsage(
            text_used=0
            if self._sources is None
            else await self._sources.text_usage(owner),
            text_limit=text_limit,
            collections_used=await self._collections.count_owned(owner),
            collections_limit=count_limit,
        )

    # Changes ------------------------------------------------------------------------

    @staticmethod
    def _title(title: str) -> str:
        stripped = title.strip()
        if not stripped:
            raise InvalidInput("the title is required")
        if len(stripped) > TITLE_MAX_LENGTH:
            raise InvalidInput("the title is too long")
        return stripped

    async def create(
        self,
        actor: Actor,
        *,
        title: str,
        owner_organization_id: uuid.UUID | None,
    ) -> CollectionView:
        owner = self._owner_for(actor, owner_organization_id)
        if not policy.can_create_collection_for(
            actor,
            owner_user_id=owner.user_id,
            owner_organization_id=owner.organization_id,
        ):
            raise ForbiddenRole("your role cannot create collections here")
        clean_title = self._title(title)
        _, count_limit = await self._limits(owner)
        prefix = "o" if owner.organization_id is not None else "u"
        key = f"{prefix}-{secrets.token_hex(4)}"
        # The id follows the key, as for imported bundles, so publishing upserts onto it.
        collection = Collection(
            id=collection_id_for(key),
            key=key,
            title=clean_title,
            owner_user_id=owner.user_id,
            owner_organization_id=owner.organization_id,
            visibility=Visibility.PRIVATE,
        )
        now = self._clock.now()
        async with self._tx.begin() as tx:
            # Counted under the owner's lock, so concurrent creates cannot both pass.
            await self._collections.lock_owner(owner, tx)
            used = await self._collections.count_owned(owner, tx)
            if used >= count_limit:
                raise QuotaExceeded(unit="collections", used=used, limit=count_limit)
            await self._collections.create(collection, now, tx)
            await self._audit.record(
                self._access.event(actor, AuditAction.COLLECTION_CREATED, collection),
                tx,
            )
        [view] = await self._views(actor, [collection])
        return view

    def _check_visibility(
        self, actor: Actor, collection: Collection, visibility: Visibility
    ) -> None:
        if collection.is_system:
            raise SystemCollectionReadOnly("the system corpus is always public")
        if not policy.can_set_visibility(actor, collection, visibility):
            raise ForbiddenRole(f"your role cannot make this {visibility.value}")

    async def rename(
        self, actor: Actor, collection_id: uuid.UUID, title: str
    ) -> CollectionView:
        return await self.update(actor, collection_id, title=title)

    async def set_visibility(
        self, actor: Actor, collection_id: uuid.UUID, visibility: Visibility
    ) -> CollectionView:
        return await self.update(actor, collection_id, visibility=visibility)

    async def update(
        self,
        actor: Actor,
        collection_id: uuid.UUID,
        *,
        title: str | None = None,
        visibility: Visibility | None = None,
    ) -> CollectionView:
        """Change the title and the visibility together: both are applied, or neither.

        Every permission and input check runs before the first write, and the writes and
        their audit events share one transaction.

        Raises:
            CollectionNotFoundForActor: If the collection is missing or hidden.
            SystemCollectionReadOnly: If it is the system corpus and the change is not allowed.
            ForbiddenRole: If the actor's role cannot make a requested change.
            InvalidInput: If the title is empty or too long.
        """
        if title is None:
            collection = await self._access.visible(actor, collection_id)
        else:
            collection = await self._access.writable(
                actor, collection_id, system_for_superadmin=True
            )
        new_title = None if title is None else self._title(title)
        if visibility is not None:
            self._check_visibility(actor, collection, visibility)
        now = self._clock.now()
        async with self._tx.begin() as tx:
            if new_title is not None:
                await self._collections.rename(collection_id, new_title, now, tx)
                await self._audit.record(
                    self._access.event(
                        actor,
                        AuditAction.COLLECTION_RENAMED,
                        collection,
                        **{"from": collection.title, "to": new_title},
                    ),
                    tx,
                )
            if visibility is not None and collection.visibility is not visibility:
                await self._collections.set_visibility(
                    collection_id, visibility, now, tx
                )
                await self._audit.record(
                    self._access.event(
                        actor,
                        AuditAction.COLLECTION_VISIBILITY_CHANGED,
                        collection,
                        **{"from": collection.visibility.value, "to": visibility.value},
                    ),
                    tx,
                )
        return await self.get(actor, collection_id)

    async def delete(self, actor: Actor, collection_id: uuid.UUID) -> None:
        """Hide the collection at once, then retire its releases and drop its points.

        Rows that a conversation cites stay, so old answers keep their sources. The
        authored content goes: quotas no longer count it, so keeping it would let
        storage grow without bound.
        """
        collection = await self._access.writable(
            actor, collection_id, system_for_superadmin=True
        )
        async with self._tx.begin() as tx:
            await self._collections.mark_deleted(collection_id, self._clock.now(), tx)
            if self._sources is not None:
                await self._sources.purge_content(collection_id, tx)
            await self._audit.record(
                self._access.event(actor, AuditAction.COLLECTION_DELETED, collection),
                tx,
            )
        await self._discard(collection_id)

    async def purge_deleted(self, *, budget: timedelta | None = None) -> int:
        """Retire and unindex collections deleted along with their organization.

        With a `budget`, no collection is started once it is spent; the rest wait for the
        next run, which keeps a scheduled run inside its time limit.
        """
        started = self._clock.now()
        purged = 0
        for collection_id in await self._collections.deleted_with_releases():
            if budget is not None and self._clock.now() - started >= budget:
                break
            # An organization's deletion only marks its collections: content stays.
            if self._sources is not None:
                async with self._tx.begin() as tx:
                    await self._sources.purge_content(collection_id, tx)
            await self._discard(collection_id)
            purged += 1
        return purged

    async def _discard(self, collection_id: uuid.UUID) -> None:
        """Unindex the collection's points and retire and purge its releases."""
        release_ids = await self._collections.live_release_ids(collection_id)
        if release_ids:
            items = await self._corpus.index_items(release_ids)
            await self._index.delete([item.chunk_version_id for item in items])
            await self._corpus.retire(release_ids, self._clock.now())
        await self._corpus.purge_retired(collection_id)
