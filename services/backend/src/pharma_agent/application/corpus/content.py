"""Authored content of a collection: documents, glossary and colloquial names (spec §5)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from pharma_agent.application.corpus.access import CollectionAccess
from pharma_agent.application.corpus.collections import QuotaPolicy, owner_limits
from pharma_agent.application.corpus.errors import (
    CollectionNotFoundForActor,
    DocumentKeyTaken,
    QuotaExceeded,
)
from pharma_agent.application.errors import (
    InvalidInput,
    PayloadTooLarge,
)
from pharma_agent.domain.access.models import Actor
from pharma_agent.domain.account.ports import AccountRepository
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.audit.ports import AuditLog
from pharma_agent.domain.corpus.authoring import section_choices, slugify
from pharma_agent.domain.corpus.bundle import (
    ColloquialMappingRecord,
    DocumentKind,
    GlossaryEntry,
)
from pharma_agent.domain.corpus.models import (
    Collection,
    CollectionNotFound,
    CollectionOwner,
)
from pharma_agent.domain.corpus.ports import CollectionRepository
from pharma_agent.domain.corpus.source import (
    DocumentKeyConflict,
    DocumentSummary,
    SourceDocument,
    SourceRepository,
    document_problem,
)
from pharma_agent.domain.organizations.ports import OrganizationRepository
from pharma_agent.domain.shared.clock import Clock
from pharma_agent.domain.shared.transaction import Transaction, TransactionFactory

__all__ = ["ColloquialMappingRecord", "GlossaryEntry"]


class DocumentInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: DocumentKind = DocumentKind.DRUG_MONOGRAPH
    source_title: str = Field(default="", max_length=500)
    source_url: str | None = Field(default=None, max_length=2000)
    markdown: str = Field(min_length=1)


class DocumentView(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    key: str
    title: str
    kind: DocumentKind
    source_title: str
    source_url: str | None
    char_count: int
    updated_at: datetime


class DocumentDetail(DocumentView):
    markdown: str


class SectionChoice(BaseModel):
    key: str
    label: str


def _summary(document: DocumentSummary) -> DocumentView:
    return DocumentView(
        id=document.id,
        collection_id=document.collection_id,
        key=document.key,
        title=document.title,
        kind=document.kind,
        source_title=document.source_title,
        source_url=document.source_url,
        char_count=document.char_count,
        updated_at=document.updated_at,
    )


def _detail(document: SourceDocument) -> DocumentDetail:
    return DocumentDetail(**_summary(document).model_dump(), markdown=document.markdown)


# Glossary and colloquial names are short lookups, not documents: bound them so one request
# cannot store unlimited text outside the text quota.
MAX_METADATA_ENTRIES = 2000
MAX_METADATA_TEXT = 200
MAX_METADATA_LIST = 50
MAX_VISUAL_SIGN = 500


def _check_sizes(
    what: str, entries: list[GlossaryEntry] | list[ColloquialMappingRecord]
) -> None:
    if len(entries) > MAX_METADATA_ENTRIES:
        raise InvalidInput(f"at most {MAX_METADATA_ENTRIES} {what} entries")
    for entry in entries:
        for name, value in entry.model_dump().items():
            limit = MAX_VISUAL_SIGN if name == "visual_sign" else MAX_METADATA_TEXT
            if isinstance(value, str) and len(value) > limit:
                raise InvalidInput(f"{what} {name} is longer than {limit} characters")
            if isinstance(value, list):
                if len(value) > MAX_METADATA_LIST:
                    raise InvalidInput(
                        f"{what} {name} has more than {MAX_METADATA_LIST} items"
                    )
                # Section keys carry the document and heading path (column of 400).
                item_limit = 400 if name == "section_keys" else MAX_METADATA_TEXT
                if any(len(str(item)) > item_limit for item in value):
                    raise InvalidInput(f"{what} {name} has an item that is too long")


MAX_UPLOAD_BYTES = 1_000_000
UPLOAD_SUFFIXES = (".md", ".markdown", ".txt")


class UploadResult(BaseModel):
    """What an uploaded file would become; nothing is saved until the user saves it."""

    title: str
    markdown: str
    char_count: int


def read_upload(filename: str, data: bytes) -> UploadResult:
    """Accept UTF-8 `.md` and `.txt` files; Markdown keeps its first `# ` as title."""
    name = filename.rsplit("/", 1)[-1]
    lowered = name.lower()
    if not lowered.endswith(UPLOAD_SUFFIXES):
        raise InvalidInput("upload a .md or .txt file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise PayloadTooLarge(f"files are limited to {MAX_UPLOAD_BYTES} bytes")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidInput("the file is not UTF-8 text") from exc
    text = text.replace("\r\n", "\n").strip()
    if not text or "\x00" in text:
        raise InvalidInput("the file is empty or not text")
    title = name.rsplit(".", 1)[0].strip()
    if not lowered.endswith(".txt"):
        for line in text.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
    return UploadResult(title=title or "Tài liệu", markdown=text, char_count=len(text))


class ContentService:
    def __init__(
        self,
        *,
        collections: CollectionRepository,
        sources: SourceRepository,
        organizations: OrganizationRepository,
        accounts: AccountRepository,
        audit: AuditLog,
        tx: TransactionFactory,
        clock: Clock,
        quotas: QuotaPolicy,
    ) -> None:
        self._collections = collections
        self._sources = sources
        self._organizations = organizations
        self._accounts = accounts
        self._audit = audit
        self._tx = tx
        self._clock = clock
        self._quotas = quotas
        self._access = CollectionAccess(collections, clock)

    # Access ------------------------------------------------------------------------

    async def _visible(self, actor: Actor, collection_id: uuid.UUID) -> Collection:
        return await self._access.visible(actor, collection_id)

    async def _writable(self, actor: Actor, collection_id: uuid.UUID) -> Collection:
        # The system corpus comes from bundle imports; authoring would replace it.
        return await self._access.writable(actor, collection_id)

    async def _document(
        self, collection: Collection, document_id: uuid.UUID
    ) -> SourceDocument:
        document = await self._sources.get_document(document_id)
        if document is None or document.collection_id != collection.id:
            raise CollectionNotFoundForActor(str(document_id))
        return document

    async def _record(
        self,
        tx: Transaction,
        actor: Actor,
        action: AuditAction,
        collection: Collection,
        **details: object,
    ) -> None:
        await self._audit.record(
            self._access.event(actor, action, collection, **details), tx
        )

    # Quotas -------------------------------------------------------------------------

    @staticmethod
    def _owner(collection: Collection) -> CollectionOwner:
        return CollectionOwner(
            user_id=collection.owner_user_id,
            organization_id=collection.owner_organization_id,
        )

    async def _check_text(
        self, collection: Collection, growth: int, tx: Transaction
    ) -> None:
        """Raise if `growth` more characters exceed the owner's text quota.

        Runs inside `tx` after the owner's lock, so concurrent writes count each other.
        """
        if growth <= 0:
            return
        owner = self._owner(collection)
        limit, _ = await owner_limits(
            owner,
            organizations=self._organizations,
            accounts=self._accounts,
            quotas=self._quotas,
        )
        used = await self._sources.text_usage(owner, tx)
        if used + growth > limit:
            raise QuotaExceeded(unit="characters", used=used, limit=limit)

    @staticmethod
    def _validate(data: DocumentInput) -> None:
        problem = document_problem(data.title, data.markdown)
        if problem is not None:
            raise InvalidInput(problem)

    # Documents ----------------------------------------------------------------------

    async def list_documents(
        self, actor: Actor, collection_id: uuid.UUID
    ) -> list[DocumentView]:
        await self._visible(actor, collection_id)
        return [
            _summary(document)
            for document in await self._sources.list_documents(collection_id)
        ]

    async def get_document(
        self, actor: Actor, collection_id: uuid.UUID, document_id: uuid.UUID
    ) -> DocumentDetail:
        collection = await self._visible(actor, collection_id)
        return _detail(await self._document(collection, document_id))

    async def create_document(
        self, actor: Actor, collection_id: uuid.UUID, data: DocumentInput
    ) -> DocumentDetail:
        """Store a new document; its key is the title's slug, made unique.

        Raises:
            CollectionNotFoundForActor: If the collection is missing or hidden.
            ForbiddenRole: If the actor's role cannot write to it.
            InvalidInput: If the title or text cannot be saved.
            QuotaExceeded: If the documents or characters quota is used up.
            DocumentKeyTaken: If another writer took the key at the same moment.
        """
        collection = await self._writable(actor, collection_id)
        self._validate(data)
        async with self._tx.begin() as tx:
            # Checked and keyed under the owner's lock, so concurrent creates count
            # each other and pick different keys.
            await self._collections.lock_owner(self._owner(collection), tx)
            await self._check_document_count(collection_id, tx)
            await self._check_text(collection, len(data.markdown), tx)
            taken = await self._sources.document_keys(collection_id, tx)
            document = self._new_document(actor, collection_id, data, taken)
            try:
                await self._sources.create_document(document, tx)
            except CollectionNotFound as exc:
                raise CollectionNotFoundForActor(str(collection_id)) from exc
            except DocumentKeyConflict as exc:
                raise DocumentKeyTaken(document.key) from exc
            await self._record(
                tx,
                actor,
                AuditAction.DOCUMENT_CREATED,
                collection,
                document=document.title,
            )
        return _detail(document)

    async def _check_document_count(
        self, collection_id: uuid.UUID, tx: Transaction
    ) -> None:
        count = await self._sources.count_documents(collection_id, tx)
        if count >= self._quotas.documents_per_collection:
            raise QuotaExceeded(
                unit="documents",
                used=count,
                limit=self._quotas.documents_per_collection,
            )

    def _new_document(
        self,
        actor: Actor,
        collection_id: uuid.UUID,
        data: DocumentInput,
        taken: set[str],
    ) -> SourceDocument:
        base = slugify(data.title) or "tai-lieu"
        key, n = base, 1
        while key in taken:
            n += 1
            key = f"{base}-{n}"
        now = self._clock.now()
        return SourceDocument(
            id=uuid.uuid4(),
            collection_id=collection_id,
            key=key,
            title=data.title.strip(),
            kind=data.kind,
            source_title=data.source_title.strip(),
            source_url=data.source_url,
            markdown=data.markdown,
            char_count=len(data.markdown),
            created_by=actor.user_id,
            created_at=now,
            updated_by=actor.user_id,
            updated_at=now,
        )

    async def update_document(
        self,
        actor: Actor,
        collection_id: uuid.UUID,
        document_id: uuid.UUID,
        data: DocumentInput,
    ) -> DocumentDetail:
        collection = await self._writable(actor, collection_id)
        current = await self._document(collection, document_id)
        self._validate(data)
        updated = SourceDocument(
            id=current.id,
            collection_id=current.collection_id,
            key=current.key,
            title=data.title.strip(),
            kind=data.kind,
            source_title=data.source_title.strip(),
            source_url=data.source_url,
            markdown=data.markdown,
            char_count=len(data.markdown),
            created_by=current.created_by,
            created_at=current.created_at,
            updated_by=actor.user_id,
            updated_at=self._clock.now(),
        )
        async with self._tx.begin() as tx:
            await self._collections.lock_owner(self._owner(collection), tx)
            await self._check_text(
                collection, len(data.markdown) - current.char_count, tx
            )
            await self._sources.update_document(updated, tx)
            await self._record(
                tx,
                actor,
                AuditAction.DOCUMENT_UPDATED,
                collection,
                document=updated.title,
            )
        return _detail(updated)

    async def delete_document(
        self, actor: Actor, collection_id: uuid.UUID, document_id: uuid.UUID
    ) -> None:
        collection = await self._writable(actor, collection_id)
        document = await self._document(collection, document_id)
        async with self._tx.begin() as tx:
            await self._sources.delete_document(document_id, tx)
            await self._record(
                tx,
                actor,
                AuditAction.DOCUMENT_DELETED,
                collection,
                document=document.title,
            )

    async def upload(
        self, actor: Actor, collection_id: uuid.UUID, filename: str, data: bytes
    ) -> UploadResult:
        """Read an uploaded file as a document draft for a collection the actor may write.

        Nothing is saved: the user reviews the draft and saves it as a document.

        Raises:
            CollectionNotFoundForActor: If the collection is missing or hidden.
            SystemCollectionReadOnly: If it is the system corpus.
            ForbiddenRole: If the actor's role cannot write to it.
            InvalidInput: If the file is not UTF-8 `.md` or `.txt` text.
            PayloadTooLarge: If it is larger than `MAX_UPLOAD_BYTES`.
        """
        await self._writable(actor, collection_id)
        return read_upload(filename, data)

    # Metadata -----------------------------------------------------------------------

    async def glossary(
        self, actor: Actor, collection_id: uuid.UUID
    ) -> list[GlossaryEntry]:
        await self._visible(actor, collection_id)
        return await self._sources.glossary(collection_id)

    async def replace_glossary(
        self, actor: Actor, collection_id: uuid.UUID, entries: list[GlossaryEntry]
    ) -> list[GlossaryEntry]:
        collection = await self._writable(actor, collection_id)
        _check_sizes("glossary", entries)
        seen: set[str] = set()
        for entry in entries:
            term = entry.term.strip().casefold()
            if not term:
                raise InvalidInput("every glossary entry needs a term")
            if term in seen:
                raise InvalidInput(f"the term {entry.term} appears twice")
            seen.add(term)
        async with self._tx.begin() as tx:
            await self._sources.replace_glossary(collection_id, entries, tx)
            await self._record(
                tx,
                actor,
                AuditAction.GLOSSARY_UPDATED,
                collection,
                entries=len(entries),
            )
        return entries

    async def colloquial(
        self, actor: Actor, collection_id: uuid.UUID
    ) -> list[ColloquialMappingRecord]:
        await self._visible(actor, collection_id)
        return await self._sources.colloquial(collection_id)

    async def sections(
        self, actor: Actor, collection_id: uuid.UUID
    ) -> list[SectionChoice]:
        collection = await self._visible(actor, collection_id)
        documents = await self._sources.load_documents(collection_id)
        return [
            SectionChoice(key=key, label=label)
            for key, label in section_choices(collection, documents)
        ]

    async def replace_colloquial(
        self,
        actor: Actor,
        collection_id: uuid.UUID,
        mappings: list[ColloquialMappingRecord],
    ) -> list[ColloquialMappingRecord]:
        collection = await self._writable(actor, collection_id)
        _check_sizes("colloquial", mappings)
        known = {choice.key for choice in await self.sections(actor, collection_id)}
        keys: set[str] = set()
        for mapping in mappings:
            key = mapping.key.strip().casefold()
            if not key:
                raise InvalidInput("every colloquial name needs a key")
            if key in keys:
                raise InvalidInput(f"the name {mapping.key} appears twice")
            keys.add(key)
            unknown = [k for k in mapping.section_keys if k not in known]
            if unknown:
                raise InvalidInput(f"unknown sections: {', '.join(unknown)}")
        async with self._tx.begin() as tx:
            await self._sources.replace_colloquial(collection_id, mappings, tx)
            await self._record(
                tx,
                actor,
                AuditAction.COLLOQUIAL_UPDATED,
                collection,
                entries=len(mappings),
            )
        return mappings
