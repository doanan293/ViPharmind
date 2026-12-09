from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from pharma_lab.retrieval.engine.models import (
    ChunkRecord,
    Hit,
    Query,
    ReleaseScope,
)


class RetrievalError(Exception):
    """Search or rerank failed.

    The backend's base class `DomainError` only adds the problem+json `code`; the lab has
    no API, so the error derives from `Exception` and keeps the code.
    """

    code = "RETRIEVAL_ERROR"


class Embedder(Protocol):
    """Computes embedding vectors for texts with one model."""

    @property
    def model(self) -> str:
        """Name of the embedding model."""
        ...

    @property
    def dimension(self) -> int:
        """Length of every vector this embedder returns."""
        ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in the order of `texts`."""
        ...


class Retriever(Protocol):
    """Finds candidate chunks for queries."""

    async def search_many(
        self, queries: Sequence[Query], top_k: int, scope: ReleaseScope | None = None
    ) -> list[list[Hit]]:
        """One ranked hit list per query, same order as `queries`.

        Reads only the releases in `scope`. None means the configured default
        collections, for runs without a user (evaluation, CLI). Raises RetrievalError.
        """
        ...


class ScopeResolver(Protocol):
    """Works out which releases a user may search."""

    async def resolve(
        self, *, user_id: str, requested: Sequence[UUID] | None
    ) -> ReleaseScope:
        """What `user_id` may search now, narrowed to `requested` when given."""
        ...


class Reranker(Protocol):
    """Scores hits against a query with a reranker."""

    async def rerank(self, query: str, hits: Sequence[Hit], top_n: int) -> list[Hit]:
        """Return up to top_n hits sorted by rerank_score desc. Raises RetrievalError."""
        ...


type ChunkKey = tuple[UUID, UUID]
"""(release_id, chunk_version_id): one chunk version as published in one release."""


class CorpusReader(Protocol):
    """Read side of the corpus used by retrieval: the bundle in the lab."""

    async def current_releases(
        self, collection_keys: Sequence[str]
    ) -> dict[UUID, UUID]:
        """collection_id -> current release_id for the keys that exist and have a current release. Raises RetrievalError."""
        ...

    async def load_chunks(self, keys: Sequence[ChunkKey]) -> list[ChunkRecord]:
        """Records for the keys that exist, in no particular order. Raises RetrievalError."""
        ...
