"""Qdrant hybrid search over the corpus index (spec C §8.3, §9).

Qdrant holds vectors and routing payload only (`collection_id`, `release_ids`). A search reads
the current release of every scoped collection from Postgres, asks Qdrant for chunk version ids
and fused scores inside those releases, then loads the chunks from Postgres in one query.
"""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from qdrant_client import models

from pharma_agent.domain.corpus.ports import Embedder
from pharma_agent.domain.retrieval.models import Hit, Query, ReleaseScope
from pharma_agent.domain.retrieval.pool import round_robin
from pharma_agent.domain.retrieval.ports import ChunkKey, CorpusReader, RetrievalError

DENSE_VECTOR_NAME = "dense_vector"
BM25_SPARSE_VECTOR_NAME = "bm25_sparse_vector"
BM25_MODEL_NAME = "Qdrant/bm25"
COLLECTION_ID_KEY = "collection_id"
RELEASE_IDS_KEY = "release_ids"


def release_scope_filter(releases: Mapping[UUID, UUID]) -> models.Filter:
    """Points of each scoped collection that belong to that collection's current release."""
    branches: list[models.Condition] = [
        models.Filter(
            must=[
                models.FieldCondition(
                    key=COLLECTION_ID_KEY,
                    match=models.MatchValue(value=str(collection_id)),
                ),
                models.FieldCondition(
                    key=RELEASE_IDS_KEY, match=models.MatchValue(value=str(release_id))
                ),
            ]
        )
        for collection_id, release_id in releases.items()
    ]
    return models.Filter(should=branches)


def collection_mismatch(
    info: Any, *, name: str, model: str, dimension: int
) -> str | None:
    """Why collection `name` (its `get_collection` info) does not fit `model`, or None.

    The metadata must name `model` with `dimension` dims and the dense vectors must hold
    `dimension` values. The retriever and the index both check a collection with this.
    """
    metadata = info.config.metadata or {}
    if metadata.get("embedding_model") != model or metadata.get("dims") != dimension:
        return (
            f"collection {name} metadata {metadata!r} does not match "
            f"embedding model {model} with {dimension} dims"
        )
    vectors = info.config.params.vectors
    params = vectors.get(DENSE_VECTOR_NAME) if isinstance(vectors, dict) else vectors
    size = int(getattr(params, "size", 0))
    if size != dimension:
        return (
            f"collection {name} dense vector dimension {size} != configured {dimension}"
        )
    return None


def _scored_point(point: Any) -> tuple[UUID, UUID, float]:
    """(chunk_version_id, collection_id, fused score) of one Qdrant point."""
    payload = point.payload or {}
    return (
        UUID(str(point.id)),
        UUID(str(payload[COLLECTION_ID_KEY])),
        float(point.score or 0.0),
    )


class QdrantHybridRetriever:
    """Hybrid search in Qdrant (dense and BM25 fused by RRF), chunks loaded from Postgres."""

    def __init__(
        self,
        client: Any,
        embedder: Embedder,
        reader: CorpusReader,
        *,
        collection: str,
        scope: Sequence[str],
        prefetch_k: int = 50,
        rrf_k: int = 2,
        max_concurrent: int = 3,
    ) -> None:
        """Search Qdrant collection `collection`.

        `scope` lists the collection keys searched when no user scope is given;
        `prefetch_k` and `rrf_k` tune hybrid fusion; at most `max_concurrent` search
        requests run at a time.
        """
        self._client = client
        self._embedder = embedder
        self._reader = reader
        self._collection = collection
        self._scope = list(scope)
        self._prefetch_k = prefetch_k
        self._rrf_k = rrf_k
        self._semaphore = asyncio.Semaphore(max_concurrent)

    async def search_many(
        self,
        queries: Sequence[Query],
        top_k: int,
        scope: ReleaseScope | None = None,
        *,
        max_candidates: int | None = None,
    ) -> list[list[Hit]]:
        """One ranked hit list per query, in the order of `queries`.

        `scope` is what a user may search; None falls back to the configured
        collections, for runs without a user (CLI). All queries go to Qdrant in one
        request. With `max_candidates`, only the chunks of the round-robin pool of that
        size are loaded from Postgres and returned.

        Raises:
            RetrievalError: When embedding, Qdrant or Postgres fails, or no configured
                collection has a current release.
        """
        if not queries:
            return []
        releases = dict(scope) if scope is not None else await self._default_releases()
        if not releases:
            return [[] for _ in queries]
        vectors = await self._embedder.embed([q.text for q in queries])
        try:
            ranked = await self._search_batch(
                queries, vectors, top_k, release_scope_filter(releases)
            )
        except RetrievalError:
            raise
        except Exception as exc:
            raise RetrievalError(f"qdrant query failed: {exc}") from exc

        per_query: list[list[tuple[ChunkKey, float]]] = [
            [
                ((releases[collection_id], chunk_id), score)
                for chunk_id, collection_id, score in points
                if collection_id in releases
            ]
            for points in ranked
        ]
        ranked_keys = [[key for key, _ in scored] for scored in per_query]
        keys = (
            round_robin(ranked_keys, max_candidates)
            if max_candidates is not None
            else list(dict.fromkeys(key for row in ranked_keys for key in row))
        )
        records = {
            (record.release_id, record.chunk_version_id): record
            for record in await self._reader.load_chunks(keys)
        }
        return [
            [
                records[key].to_hit(fusion_score=score, query_text=query.text)
                for key, score in scored
                if key in records
            ]
            for query, scored in zip(queries, per_query, strict=True)
        ]

    async def _search_batch(
        self,
        queries: Sequence[Query],
        vectors: Sequence[list[float]],
        top_k: int,
        scope: models.Filter,
    ) -> list[list[tuple[UUID, UUID, float]]]:
        """Every query in one Qdrant request; the release filter sits in the prefetches.

        RRF fuses only prefetched points, so filtering the fused query again would
        only repeat the work.
        """
        requests = [
            models.QueryRequest(
                prefetch=[
                    models.Prefetch(
                        query=vector,
                        using=DENSE_VECTOR_NAME,
                        filter=scope,
                        limit=self._prefetch_k,
                    ),
                    models.Prefetch(
                        query=models.Document(text=query.text, model=BM25_MODEL_NAME),
                        using=BM25_SPARSE_VECTOR_NAME,
                        filter=scope,
                        limit=self._prefetch_k,
                    ),
                ],
                query=models.RrfQuery(rrf=models.Rrf(k=self._rrf_k)),
                limit=top_k,
                with_payload=[COLLECTION_ID_KEY],
            )
            for query, vector in zip(queries, vectors, strict=True)
        ]
        async with self._semaphore:
            responses = await self._client.query_batch_points(
                collection_name=self._collection, requests=requests
            )
        return [
            [_scored_point(point) for point in response.points]
            for response in responses
        ]

    async def verify_collection(self, *, embedding_model: str, dimension: int) -> None:
        """Raise RetrievalError unless the collection was built for this embedding model."""
        try:
            info = await self._client.get_collection(collection_name=self._collection)
        except Exception as exc:
            raise RetrievalError(
                f"cannot read collection {self._collection}: {exc}"
            ) from exc
        problem = collection_mismatch(
            info, name=self._collection, model=embedding_model, dimension=dimension
        )
        if problem is not None:
            raise RetrievalError(problem)

    async def _default_releases(self) -> dict[UUID, UUID]:
        releases = await self._reader.current_releases(self._scope)
        if not releases:
            raise RetrievalError(
                f"no current release for collections {', '.join(self._scope)}"
            )
        return releases

    async def verify_corpus(
        self, *, embedding_model: str, dimension: int
    ) -> dict[UUID, UUID]:
        """Raise RetrievalError unless the corpus is ready to search.

        The collection must match the embedding settings and every scoped corpus
        collection must have a current release (spec C §9, health `corpus`).

        Returns:
            collection_id -> current release_id of the scoped collections, so a caller
            can check that the index holds points for each.
        """
        await self.verify_collection(
            embedding_model=embedding_model, dimension=dimension
        )
        scope = sorted(set(self._scope))
        releases = await self._reader.current_releases(scope)
        if len(releases) < len(scope):
            raise RetrievalError(
                f"{len(releases)} of {len(scope)} collections in {', '.join(scope)} "
                "have a current release"
            )
        return releases
