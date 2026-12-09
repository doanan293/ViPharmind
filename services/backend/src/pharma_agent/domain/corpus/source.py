"""Content people write in the app, and the jobs that publish it (spec §4.7, §5).

Authored documents, glossary entries and colloquial names are editable; publishing turns
them into a KnowledgeBundle and runs the same import as the CLI.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pharma_agent.domain.corpus.bundle import (
    ColloquialMappingRecord,
    DocumentKind,
    GlossaryEntry,
)
from pharma_agent.domain.corpus.models import CollectionOwner
from pharma_agent.domain.shared.errors import DomainError
from pharma_agent.domain.shared.transaction import Transaction

MAX_DOCUMENT_CHARS = 200_000
MAX_TITLE_CHARS = 200


class JobStatus(StrEnum):
    """State of an ingest job: queued and running jobs are open."""

    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class JobStep(StrEnum):
    """The stage of publishing an ingest job is at."""

    BUNDLE = "bundle"
    CHUNK = "chunk"
    EMBED = "embed"
    INDEX = "index"
    PUBLISH = "publish"


OPEN_JOB_STATUSES = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})


@dataclass(frozen=True, kw_only=True)
class DocumentSummary:
    """What a list shows of an authored document: everything but its text."""

    id: uuid.UUID
    collection_id: uuid.UUID
    key: str
    title: str
    kind: DocumentKind
    source_title: str
    source_url: str | None
    char_count: int
    created_by: uuid.UUID | None
    created_at: datetime
    updated_by: uuid.UUID | None
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class SourceDocument(DocumentSummary):
    """A document authored in the app, stored as markdown in a collection."""

    markdown: str


@dataclass(frozen=True)
class IngestJob:
    """A job that publishes a collection's authored content as a new release."""

    id: uuid.UUID
    collection_id: uuid.UUID
    release_id: uuid.UUID | None
    status: JobStatus
    step: JobStep
    progress: int
    error: str | None
    requested_by: uuid.UUID | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @property
    def is_open(self) -> bool:
        """Whether the job is queued or running."""
        return self.status in OPEN_JOB_STATUSES


def document_problem(title: str, markdown: str) -> str | None:
    """Why a document's title or markdown cannot be saved, or None when it can."""
    if not title.strip():
        return "the title is required"
    if len(title.strip()) > MAX_TITLE_CHARS:
        return "the title is too long"
    if not markdown.strip():
        return "the document is empty"
    if len(markdown) > MAX_DOCUMENT_CHARS:
        return f"the document has more than {MAX_DOCUMENT_CHARS} characters"
    return None


class DocumentKeyConflict(DomainError):
    """Another document of the collection already has this key."""

    code = "DOCUMENT_KEY_CONFLICT"


class JobConflict(DomainError):
    """The collection already has a queued or running job."""

    code = "JOB_CONFLICT"


class SourceRepository(Protocol):
    """Storage of authored documents, glossary entries and colloquial names."""

    async def list_documents(self, collection_id: uuid.UUID) -> list[DocumentSummary]:
        """The collection's documents without their text, ordered by title."""
        ...

    async def load_documents(self, collection_id: uuid.UUID) -> list[SourceDocument]:
        """The collection's documents with their text, ordered by title."""
        ...

    async def get_document(self, document_id: uuid.UUID) -> SourceDocument | None:
        """The document with `document_id`, or None."""
        ...

    async def document_keys(
        self, collection_id: uuid.UUID, tx: Transaction | None = None
    ) -> set[str]:
        """Keys of every document in the collection, read inside `tx` when given."""
        ...

    async def create_document(self, document: SourceDocument, tx: Transaction) -> None:
        """Insert the document inside `tx`.

        Raises:
            DocumentKeyConflict: The key is taken in the collection.
            CollectionNotFound: The collection no longer exists.
        """
        ...

    async def update_document(self, document: SourceDocument, tx: Transaction) -> None:
        """Replace the stored fields of an existing document."""
        ...

    async def delete_document(self, document_id: uuid.UUID, tx: Transaction) -> None:
        """Delete the document."""
        ...

    async def count_documents(
        self, collection_id: uuid.UUID, tx: Transaction | None = None
    ) -> int:
        """Number of authored documents in the collection, inside `tx` when given."""
        ...

    async def count_documents_many(
        self, collection_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        """Number of authored documents of each collection, zero included, read at once."""
        ...

    async def purge_content(self, collection_id: uuid.UUID, tx: Transaction) -> None:
        """Delete the documents, glossary and colloquial names of a deleted collection."""
        ...

    async def text_usage(
        self, owner: CollectionOwner, tx: Transaction | None = None
    ) -> int:
        """Characters of authored text across the owner's live collections.

        Read inside `tx` when one is given.
        """
        ...

    async def glossary(self, collection_id: uuid.UUID) -> list[GlossaryEntry]:
        """The collection's glossary, in stored order."""
        ...

    async def replace_glossary(
        self,
        collection_id: uuid.UUID,
        entries: list[GlossaryEntry],
        tx: Transaction,
    ) -> None:
        """Replace the collection's glossary with `entries`, kept in order."""
        ...

    async def colloquial(
        self, collection_id: uuid.UUID
    ) -> list[ColloquialMappingRecord]:
        """The collection's colloquial names, in stored order."""
        ...

    async def replace_colloquial(
        self,
        collection_id: uuid.UUID,
        mappings: list[ColloquialMappingRecord],
        tx: Transaction,
    ) -> None:
        """Replace the collection's colloquial names with `mappings`, kept in order."""
        ...


class IngestJobRepository(Protocol):
    """Storage of ingest jobs."""

    async def get(self, job_id: uuid.UUID) -> IngestJob | None:
        """The job with `job_id`, or None."""
        ...

    async def open_for(self, collection_id: uuid.UUID) -> IngestJob | None:
        """The collection's queued or running job, if any."""
        ...

    async def create(self, job: IngestJob, tx: Transaction) -> None:
        """Insert the job inside `tx`.

        Raises:
            JobConflict: The collection already has an open job.
            CollectionNotFound: The collection no longer exists.
        """
        ...

    async def update(self, job: IngestJob, *, expected: IngestJob) -> bool:
        """Write `job` if the stored job still has `expected`'s status and attempts.

        A compare-and-set: it returns False and writes nothing when another writer (a
        newer runner, or a publish that marked the job stale) changed it first. Updates
        commit on their own so readers see them at once.
        """
        ...

    async def list_recent(self, *, limit: int) -> list[IngestJob]:
        """The newest `limit` jobs across all collections."""
        ...


class JobDispatcher(Protocol):
    """Runs ingest jobs in the background."""

    async def enqueue(self, job_id: uuid.UUID) -> None:
        """Arrange for the job to run soon, outside the current request."""
        ...
