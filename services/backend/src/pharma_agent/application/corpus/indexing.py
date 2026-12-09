"""Embed and index the chunks of a release, batch by batch (spec C §8.2 steps 7-8).

Vectors never pile up in memory and never touch Postgres: each batch takes its vectors from
the bundle or the embedder and goes to Qdrant at once. A rerun after a failure skips the
points Qdrant already holds, so it resumes where the last run stopped.
"""

import asyncio
import itertools
import uuid
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from pharma_agent.domain.corpus.models import CorpusImportError, IndexItem
from pharma_agent.domain.corpus.ports import Embedder, VectorIndex


class IndexCounts(BaseModel):
    """Points written by one `IndexWriter.write`, and where their vectors came from."""

    model_config = ConfigDict(frozen=True)

    upserted: int
    updated: int
    embeddings_from_bundle: int
    embeddings_computed: int


class IndexSplit(BaseModel):
    """Where each item of an index run gets its point.

    `existing` items already have a point. `new` items need one, and `to_embed` is the part
    of `new` whose vector is not in the bundle, so it goes to the embedder. Each list keeps
    the order of the items given.
    """

    model_config = ConfigDict(frozen=True)

    existing: list[IndexItem]
    new: list[IndexItem]
    to_embed: list[IndexItem]

    @property
    def from_bundle(self) -> int:
        """How many new items take their vector from the bundle."""
        return len(self.new) - len(self.to_embed)


def split_items(
    items: Sequence[IndexItem],
    present: set[uuid.UUID],
    bundled: Mapping[str, Sequence[float]],
    *,
    overwrite: bool = False,
) -> IndexSplit:
    """Decide for each item whether it is kept, taken from the bundle, or embedded.

    The one rule behind both the import plan and the writer, so the counts shown before
    an import match what it then embeds. With `overwrite` every item is written anew.
    """
    existing: list[IndexItem] = []
    new: list[IndexItem] = []
    to_embed: list[IndexItem] = []
    for item in items:
        if not overwrite and item.chunk_version_id in present:
            existing.append(item)
            continue
        new.append(item)
        if item.embedding_text_sha256 not in bundled:
            to_embed.append(item)
    return IndexSplit(existing=existing, new=new, to_embed=to_embed)


class IndexWriter:
    """Writes index items to the vector index in concurrent batches."""

    def __init__(
        self,
        index: VectorIndex,
        embedder: Embedder,
        *,
        batch_size: int,
        max_concurrent: int,
    ) -> None:
        """Configure the writer.

        Raises:
            ValueError: If `batch_size` or `max_concurrent` is below 1.
        """
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self._index = index
        self._embedder = embedder
        self._batch_size = batch_size
        self._max_concurrent = max_concurrent

    async def write(
        self,
        items: Sequence[IndexItem],
        *,
        bundled: Mapping[str, Sequence[float]],
        overwrite: bool = False,
    ) -> IndexCounts:
        """Upsert the points Qdrant lacks and refresh the release ids of the rest.

        With `overwrite` every point is upserted. Counts are per point.
        """
        present = (
            set()
            if overwrite
            else await self._index.existing_ids(
                [item.chunk_version_id for item in items]
            )
        )
        split = split_items(items, present, bundled, overwrite=overwrite)
        new, existing = split.new, split.existing
        batches = itertools.batched(new, self._batch_size)
        counts = {"bundle": 0, "computed": 0}

        async def worker() -> None:
            # The workers share one iterator, so each takes the next unclaimed batch.
            for batch in batches:
                await self._write_batch(batch, bundled, counts)

        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(self._max_concurrent):
                    group.create_task(worker())
        except ExceptionGroup as errors:
            raise errors.exceptions[0] from errors
        if existing:
            await self._index.set_release_ids(existing)
        return IndexCounts(
            upserted=len(new),
            updated=len(existing),
            embeddings_from_bundle=counts["bundle"],
            embeddings_computed=counts["computed"],
        )

    async def _write_batch(
        self,
        batch: Sequence[IndexItem],
        bundled: Mapping[str, Sequence[float]],
        counts: dict[str, int],
    ) -> None:
        vectors: dict[str, Sequence[float]] = {}
        texts: dict[str, str] = {}
        for item in batch:
            sha = item.embedding_text_sha256
            if sha in bundled:
                vectors[sha] = bundled[sha]
                counts["bundle"] += 1
            else:
                texts.setdefault(sha, item.embedding_text)
                counts["computed"] += 1
        if texts:
            hashes = list(texts)
            embedded = await self._embedder.embed([texts[sha] for sha in hashes])
            dimension = self._embedder.dimension
            if len(embedded) != len(hashes) or any(
                len(vector) != dimension for vector in embedded
            ):
                raise CorpusImportError(
                    f"{self._embedder.model} returned {len(embedded)} vectors for "
                    f"{len(hashes)} texts, or vectors without {dimension} dims"
                )
            vectors.update(zip(hashes, embedded, strict=True))
        await self._index.upsert(batch, vectors)
