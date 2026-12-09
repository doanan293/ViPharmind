from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from pharma_agent.domain.retrieval.models import (
    ChunkRecord,
    Hit,
    Query,
    ReleaseScope,
)
from pharma_agent.domain.shared.errors import DomainError


class RetrievalError(DomainError):
    """Search or rerank failed."""

    code = "RETRIEVAL_ERROR"


class Retriever(Protocol):
    """Finds candidate chunks for queries."""

    async def search_many(
        self,
        queries: Sequence[Query],
        top_k: int,
        scope: ReleaseScope | None = None,
        *,
        max_candidates: int | None = None,
    ) -> list[list[Hit]]:
        """One ranked hit list per query, same order as `queries`.

        Reads only the releases in `scope`. None means the configured default
        collections, for runs without a user (CLI). With `max_candidates`, only the
        chunks of the round-robin pool of that size (`pool.round_robin`) are returned,
        so no other chunk is loaded. A pooled chunk missing in Postgres (its release
        was deleted after the vector search) is dropped and not back-filled from lower
        ranks, so a list may hold fewer hits than the pool allows. Raises
        RetrievalError.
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
    """Read side of the corpus schema used by retrieval."""

    async def current_releases(
        self, collection_keys: Sequence[str]
    ) -> dict[UUID, UUID]:
        """collection_id -> current release_id for the keys that exist and have a current release. Raises RetrievalError."""
        ...

    async def load_chunks(self, keys: Sequence[ChunkKey]) -> list[ChunkRecord]:
        """Records for the keys that exist, in no particular order. Raises RetrievalError."""
        ...
