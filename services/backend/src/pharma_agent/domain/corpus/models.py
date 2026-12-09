"""Corpus collections, releases and the row-shaped snapshot of a knowledge bundle.

Framework-free. `build_snapshot` turns a `KnowledgeBundle` into the rows of spec C §6.2. It
takes the bundle's chunks as they are, after checking each one's hash and id against its
content, so the repository only stores what the domain checked.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from pharma_agent.domain.corpus.bundle import (
    ChunkRecord,
    ColloquialMappingRecord,
    GlossaryEntry,
    KnowledgeBundle,
)
from pharma_agent.domain.corpus.enrichment import compose_embedding_text
from pharma_agent.domain.corpus.identity import (
    CORPUS_NAMESPACE,
    canonical_json,
    chunk_version_id,
    sha256_hex,
)
from pharma_agent.domain.retrieval.models import ColloquialMapping, TermAnnotation
from pharma_agent.domain.shared.errors import DomainError


class Visibility(StrEnum):
    """Who may read a collection: its owner, the owner's organization or everyone."""

    PRIVATE = "private"
    ORGANIZATION = "organization"
    PUBLIC = "public"


class ReleaseStatus(StrEnum):
    """Lifecycle of a release: building, then ready to publish, then retired."""

    BUILDING = "building"
    READY = "ready"
    RETIRED = "retired"


class CorpusError(DomainError):
    """Base class of the corpus domain errors."""

    code = "CORPUS_ERROR"


class CorpusImportError(CorpusError):
    """A knowledge bundle could not be turned into release rows."""

    code = "CORPUS_IMPORT_FAILED"


class CollectionNotFound(CorpusError):
    """No collection has the requested key."""

    code = "COLLECTION_NOT_FOUND"


class ReleaseNotFound(CorpusError):
    """No release has the requested id."""

    code = "RELEASE_NOT_FOUND"


class ReleaseNotPublishable(CorpusError):
    """Only a ready release can be published."""

    code = "RELEASE_NOT_PUBLISHABLE"


class NoEarlierRelease(CorpusError):
    """A rollback found no release published before the current one."""

    code = "NO_EARLIER_RELEASE"


class IndexMismatch(CorpusError):
    """The vector index does not match the configured embedding model or dimension."""

    code = "CORPUS_INDEX_MISMATCH"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Collection(_Frozen):
    """A named set of documents with its owner, visibility and current release."""

    id: uuid.UUID
    key: str
    title: str
    owner_user_id: uuid.UUID | None = None
    owner_organization_id: uuid.UUID | None = None
    visibility: Visibility = Visibility.PRIVATE
    current_release_id: uuid.UUID | None = None

    @property
    def is_system(self) -> bool:
        """No owner: the shared corpus that only superadmin manages."""
        return self.owner_user_id is None and self.owner_organization_id is None


@dataclass(frozen=True)
class CollectionOwner:
    """Who a collection belongs to: a user, an organization, or neither (the system)."""

    user_id: uuid.UUID | None = None
    organization_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        """Reject an owner that is both a user and an organization.

        Raises:
            ValueError: both `user_id` and `organization_id` are set.
        """
        if self.user_id is not None and self.organization_id is not None:
            raise ValueError("a collection has one owner")

    @property
    def is_system(self) -> bool:
        """No owner: the shared system corpus."""
        return self.user_id is None and self.organization_id is None


class ReleaseStats(_Frozen):
    """Row and embedding counts recorded for one release."""

    documents: int = 0
    sections: int = 0
    chunks: int = 0
    glossary_entries: int = 0
    colloquial_mappings: int = 0
    embeddings_from_bundle: int = 0
    embeddings_computed: int = 0
    points_upserted: int = 0
    points_updated: int = 0


class Release(_Frozen):
    """One numbered import of a collection's bundle."""

    id: uuid.UUID
    collection_id: uuid.UUID
    number: int
    status: ReleaseStatus
    bundle_digest: str
    chunker_version: str
    embedding_model: str
    stats: ReleaseStats | None = None
    created_at: datetime
    ready_at: datetime | None = None
    published_at: datetime | None = None
    retired_at: datetime | None = None


class ReleaseSummary(_Frozen):
    """A release with its collection key, chunk count and whether it is current."""

    collection_key: str
    release: Release
    chunk_count: int
    current: bool


class Document(_Frozen):
    """A document row of a collection; its id is derived from the collection and key."""

    id: uuid.UUID
    collection_id: uuid.UUID
    key: str
    title: str
    source_title: str


class ChunkVersion(_Frozen):
    """An immutable chunk with its text, embedding text and enrichment.

    The id is derived from the content, so releases share unchanged chunks.
    """

    id: uuid.UUID
    document_id: uuid.UUID
    ordinal: int
    section_keys: list[str]
    headings: list[str]
    chunk_text: str
    context_header: str
    embedding_text: str
    embedding_text_sha256: str
    start_page: int | None
    end_page: int | None
    term_annotations: list[TermAnnotation] = Field(default_factory=list)
    colloquial: ColloquialMapping | None = None
    chunker_version: str


class ReleaseChunk(_Frozen):
    """Membership of a chunk version in a release, at its ordinal in the document."""

    chunk_version_id: uuid.UUID
    document_id: uuid.UUID
    ordinal: int


class CorpusSnapshot(_Frozen):
    """Everything one import writes, computed before touching storage."""

    collection: Collection
    bundle_digest: str
    chunker_version: str
    documents: list[Document]
    chunks: list[ChunkVersion]
    release_chunks: list[ReleaseChunk]
    glossary: list[GlossaryEntry]
    colloquial_mappings: list[ColloquialMappingRecord]

    def stats(self) -> ReleaseStats:
        """Row counts of this snapshot; the embedding and index counts stay zero."""
        return ReleaseStats(
            documents=len(self.documents),
            chunks=len(self.release_chunks),
            glossary_entries=len(self.glossary),
            colloquial_mappings=len(self.colloquial_mappings),
        )


class IndexItem(_Frozen):
    """What the vector index stores for one chunk version; payload carries no text."""

    chunk_version_id: uuid.UUID
    collection_id: uuid.UUID
    document_id: uuid.UUID
    embedding_text: str
    embedding_text_sha256: str
    release_ids: list[uuid.UUID]


class PurgeResult(_Frozen):
    """Row counts removed and kept when retired releases are purged."""

    release_chunks_deleted: int = 0
    chunk_versions_deleted: int = 0
    chunk_versions_kept: int = 0
    sections_deleted: int = 0
    documents_deleted: int = 0


def estimate_tokens(text: str) -> int:
    """Estimated tokens of `text`: its length over `CHARS_PER_TOKEN_ESTIMATE`, rounded up."""
    return -(-len(text) // CHARS_PER_TOKEN_ESTIMATE)


def collection_id_for(key: str) -> uuid.UUID:
    """Stable id of the collection with `key`."""
    return uuid.uuid5(CORPUS_NAMESPACE, f"collection\x1f{key}")


def document_id_for(collection_id: uuid.UUID, key: str) -> uuid.UUID:
    """Stable id of the document with `key` in a collection."""
    return uuid.uuid5(CORPUS_NAMESPACE, f"document\x1f{collection_id}\x1f{key}")


# A refused import names this many offending chunks, then counts the rest.
MAX_CHUNKS_NAMED = 10
# A rough token count for a text: characters divided by this, rounded up. Only used to show
# an import's embedding cost before it starts; the embedding provider counts for itself.
CHARS_PER_TOKEN_ESTIMATE = 3


def bundle_digest(bundle: KnowledgeBundle) -> str:
    """Sha256 of the knowledge content and the chunker that made its chunks.

    The rest of the manifest and precomputed vectors are excluded.
    """
    content = {
        "documents": [record.model_dump(mode="json") for record in bundle.documents],
        "chunks": [record.model_dump(mode="json") for record in bundle.chunks],
        "glossary": [entry.model_dump(mode="json") for entry in bundle.glossary],
        "colloquial_mappings": [
            mapping.model_dump(mode="json") for mapping in bundle.colloquial_mappings
        ],
        "chunker_version": bundle.manifest.chunker_version,
    }
    return sha256_hex(canonical_json(content))


def identity_chunker_version(chunker_version: str) -> str:
    """The chunker name a chunk id is computed with: `chunker_version` before any ``+``.

    pharma-lab labels research switches as suffixes ("chunker-v2+t1+plain"); the chunk
    ids of every variant use the bare chunker name.
    """
    return chunker_version.split("+", 1)[0]


# Research variant of the lab chunker that indexes the chunk text without enrichment.
PLAIN_SWITCH = "+plain"


def _composed_text_problem(chunk: ChunkRecord, chunker_version: str) -> str | None:
    """Problem when `embedding_text` is not composed from the chunk's own fields.

    The backend stores the fields, not the embedding text, and rebuilds it from them;
    text composed otherwise would not match the vectors keyed by its hash.
    """
    composed = compose_embedding_text(
        context_header=chunk.context_header,
        chunk_text=chunk.chunk_text,
        colloquial=chunk.colloquial,
        terms=chunk.term_annotations,
    )
    if composed == chunk.embedding_text:
        return None
    if PLAIN_SWITCH in chunker_version:
        return (
            f"embedding_text is not composed from its fields: {chunker_version} is a "
            "research-only variant that production does not import"
        )
    return (
        "embedding_text does not match its context header, terms and colloquial names"
    )


def _chunk_problems(
    chunk: ChunkRecord, document_id: uuid.UUID, chunker_version: str
) -> list[str]:
    """What is wrong with `chunk`'s hash, id or embedding text, recomputed from it."""
    problems: list[str] = []
    composed = _composed_text_problem(chunk, chunker_version)
    if composed is not None:
        problems.append(composed)
    if sha256_hex(chunk.embedding_text) != chunk.embedding_text_sha256:
        problems.append("embedding_text_sha256 does not match embedding_text")
    expected = chunk_version_id(
        document_id,
        chunk.section_keys,
        chunk.chunk_text,
        chunk.embedding_text,
        identity_chunker_version(chunker_version),
    )
    if chunk.chunk_version_id != expected:
        problems.append(f"chunk_version_id is not {expected}")
    return problems


def _check_chunks(
    chunks: Sequence[ChunkRecord],
    document_ids: dict[str, uuid.UUID],
    chunker_version: str,
) -> None:
    """Refuse chunks of unknown documents, edited content or a wrong id.

    Raises:
        CorpusImportError: naming up to ``MAX_CHUNKS_NAMED`` chunks as
            ``document_key#ordinal`` with their id and problems.
    """
    offending: list[str] = []
    for chunk in chunks:
        document_id = document_ids.get(chunk.document_key)
        problems = (
            [f"unknown document {chunk.document_key}"]
            if document_id is None
            else _chunk_problems(chunk, document_id, chunker_version)
        )
        if problems:
            offending.append(
                f"{chunk.document_key}#{chunk.ordinal} ({chunk.chunk_version_id}): "
                + ", ".join(problems)
            )
    if offending:
        named = "; ".join(offending[:MAX_CHUNKS_NAMED])
        rest = len(offending) - MAX_CHUNKS_NAMED
        more = f"; and {rest} more" if rest > 0 else ""
        raise CorpusImportError(
            f"chunks.jsonl: {len(offending)} chunks do not match their content: "
            f"{named}{more}"
        )


def _chunk_version(
    chunk: ChunkRecord, document_id: uuid.UUID, chunker_version: str
) -> ChunkVersion:
    return ChunkVersion(
        id=chunk.chunk_version_id,
        document_id=document_id,
        ordinal=chunk.ordinal,
        section_keys=list(chunk.section_keys),
        headings=list(chunk.headings),
        chunk_text=chunk.chunk_text,
        context_header=chunk.context_header,
        embedding_text=chunk.embedding_text,
        embedding_text_sha256=chunk.embedding_text_sha256,
        start_page=chunk.start_page,
        end_page=chunk.end_page,
        term_annotations=list(chunk.term_annotations),
        colloquial=chunk.colloquial,
        chunker_version=chunker_version,
    )


def build_snapshot(bundle: KnowledgeBundle) -> CorpusSnapshot:
    """Rows for one release of `bundle`, its chunks taken as they are.

    Raises:
        CorpusImportError: a chunk names an unknown document, its
            ``embedding_text_sha256`` is not the sha256 of its ``embedding_text``, its
            ``chunk_version_id`` is not the one its content gives, its
            ``embedding_text`` is not composed from its header, terms and colloquial
            names (as in research ``+plain`` bundles), or two chunks share an id. Nothing is stored for a refused bundle.
    """
    manifest = bundle.manifest
    # Without an owner the collection is the public system corpus. A collection a user
    # or organization created keeps its owner and visibility: the repository upserts
    # on the key and never overwrites them.
    collection = Collection(
        id=collection_id_for(manifest.collection.key),
        key=manifest.collection.key,
        title=manifest.collection.title,
        visibility=Visibility.PUBLIC,
    )
    documents = [
        Document(
            id=document_id_for(collection.id, record.key),
            collection_id=collection.id,
            key=record.key,
            title=record.title,
            source_title=record.source.title,
        )
        for record in bundle.documents
    ]
    document_ids = {document.key: document.id for document in documents}
    _check_chunks(bundle.chunks, document_ids, manifest.chunker_version)

    chunks: dict[uuid.UUID, ChunkVersion] = {}
    for record in bundle.chunks:
        if record.chunk_version_id in chunks:
            raise CorpusImportError(
                f"{record.document_key}#{record.ordinal}: chunk repeats the identity "
                "of another chunk"
            )
        chunks[record.chunk_version_id] = _chunk_version(
            record, document_ids[record.document_key], manifest.chunker_version
        )

    return CorpusSnapshot(
        collection=collection,
        bundle_digest=bundle_digest(bundle),
        chunker_version=manifest.chunker_version,
        documents=documents,
        chunks=list(chunks.values()),
        release_chunks=[
            ReleaseChunk(
                chunk_version_id=chunk.id,
                document_id=chunk.document_id,
                ordinal=chunk.ordinal,
            )
            for chunk in chunks.values()
        ],
        glossary=list(bundle.glossary),
        colloquial_mappings=list(bundle.colloquial_mappings),
    )


def releases_to_retire(
    releases: Sequence[Release], current_release_id: uuid.UUID | None, keep: int
) -> list[Release]:
    """Spec C §8.5 step 1: not current and not among the `keep` newest live releases."""
    if keep < 0:
        raise ValueError("keep must be zero or positive")
    live = sorted(
        (
            release
            for release in releases
            if release.status is not ReleaseStatus.RETIRED
        ),
        key=lambda release: release.number,
        reverse=True,
    )
    kept = {release.id for release in live[:keep]}
    return [
        release
        for release in live
        if release.id not in kept and release.id != current_release_id
    ]
