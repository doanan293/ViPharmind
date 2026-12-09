"""Import a knowledge bundle as a new corpus release (spec C §8.2).

The only ingest path: `python scripts/corpus.py import` and the publish jobs of authored
collections both call it. Every step is idempotent on hashed ids, so rerunning after a
failure resumes the `building` release and embeds only the chunks Qdrant does not hold yet.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from pharma_agent.application.corpus.indexing import IndexWriter, split_items
from pharma_agent.domain.corpus.bundle import KnowledgeBundle, model_slug
from pharma_agent.domain.corpus.models import (
    CorpusImportError,
    CorpusSnapshot,
    IndexItem,
    Release,
    ReleaseNotFound,
    ReleaseStatus,
    build_snapshot,
    estimate_tokens,
)
from pharma_agent.domain.corpus.ports import (
    CorpusRepository,
    Embedder,
    VectorIndex,
)
from pharma_agent.domain.corpus.source import JobStep
from pharma_agent.domain.shared.clock import Clock


class ImportOutcome(StrEnum):
    """How an import ended: a new release built, a ready release reused, or the current one kept."""

    IMPORTED = "imported"
    REUSED = "reused"
    NO_CHANGE = "no_change"


class ImportReport(BaseModel):
    """The result of one import: its outcome, the collection and the stored release."""

    model_config = ConfigDict(frozen=True)

    outcome: ImportOutcome
    collection_key: str
    release: Release
    published: bool


# Loads the vectors a bundle ships for (model, dims), keyed by embedding_text_sha256, and
# returns an empty mapping when it ships none. The CLI passes
# `functools.partial(read_bundle_embeddings, directory, manifest)`.
type BundleEmbeddings = Callable[[str, int], Mapping[str, Sequence[float]]]
type StepCallback = Callable[[JobStep], Awaitable[None]]


def bundle_vectors(
    embeddings: BundleEmbeddings, model: str, dimension: int
) -> Mapping[str, Sequence[float]]:
    """Precomputed vectors the bundle ships for `model`, keyed by embedding_text_sha256.

    Raises CorpusImportError when a vector has another length than `dimension`.
    """
    vectors = embeddings(model, dimension)
    wrong = sorted(sha for sha, vector in vectors.items() if len(vector) != dimension)
    if wrong:
        raise CorpusImportError(
            f"embeddings/{model_slug(model)}.jsonl: {len(wrong)} vectors do not have "
            f"{dimension} dims, first {wrong[0]}"
        )
    return vectors


class ImportPlan(BaseModel):
    """What an import would write to the vector index, counted before it starts.

    `chunks` is every chunk of the bundle; `in_index` already have a point, `from_bundle`
    take a vector shipped with the bundle, and `to_embed` go to the embedding model, which
    costs about `to_embed_tokens` tokens.
    """

    model_config = ConfigDict(frozen=True)

    chunks: int
    from_bundle: int
    in_index: int
    to_embed: int
    to_embed_tokens: int


class ImportKnowledgeBundle:
    """Imports a knowledge bundle into the corpus and the vector index."""

    def __init__(
        self,
        repository: CorpusRepository,
        index: VectorIndex,
        embedder: Embedder,
        clock: Clock,
        *,
        embed_batch_size: int,
        embed_max_concurrent: int,
    ) -> None:
        """Wire the use case; the batch size and concurrency bound the embedding calls."""
        self._repository = repository
        self._index = index
        self._embedder = embedder
        self._clock = clock
        self._writer = IndexWriter(
            index,
            embedder,
            batch_size=embed_batch_size,
            max_concurrent=embed_max_concurrent,
        )

    async def __call__(
        self,
        bundle: KnowledgeBundle,
        *,
        embeddings: BundleEmbeddings,
        publish: bool,
        on_step: StepCallback | None = None,
    ) -> ImportReport:
        """Import `bundle` as a release and publish it when `publish` is set.

        An unchanged bundle reuses its release, and its vectors are read only to restore
        points the index lost.

        `on_step` hears each stage as it starts, for progress shown to a user.
        """

        async def step(name: JobStep) -> None:
            if on_step is not None:
                await on_step(name)

        model = self._embedder.model
        await step(JobStep.CHUNK)
        snapshot = build_snapshot(bundle)
        key = snapshot.collection.key

        current = await self._current_release(key)
        if current is not None and (
            current.bundle_digest,
            current.chunker_version,
            current.embedding_model,
        ) == (snapshot.bundle_digest, snapshot.chunker_version, model):
            await self._restore_points(snapshot, embeddings, current)
            return ImportReport(
                outcome=ImportOutcome.NO_CHANGE,
                collection_key=key,
                release=current,
                published=True,
            )

        vectors = bundle_vectors(embeddings, model, self._embedder.dimension)
        await self._index.ensure_collection()
        existing = await self._repository.find_release(
            snapshot.collection.id,
            bundle_digest=snapshot.bundle_digest,
            chunker_version=snapshot.chunker_version,
            embedding_model=model,
        )
        if existing is not None and existing.status is ReleaseStatus.READY:
            release, outcome = existing, ImportOutcome.REUSED
            await self._restore_points(snapshot, embeddings, release)
        else:
            release = await self._repository.stage_release(
                snapshot,
                release_id=existing.id if existing is not None else uuid.uuid4(),
                embedding_model=model,
                at=self._clock.now(),
            )
            await step(JobStep.EMBED)
            await self._build(snapshot, vectors, release)
            outcome = ImportOutcome.IMPORTED

        if publish:
            await step(JobStep.PUBLISH)
            await self._repository.publish(release.id, self._clock.now())
        stored = await self._repository.get_release(release.id)
        if stored is None:
            raise ReleaseNotFound(str(release.id))
        return ImportReport(
            outcome=outcome, collection_key=key, release=stored, published=publish
        )

    async def plan(
        self, bundle: KnowledgeBundle, *, embeddings: BundleEmbeddings
    ) -> ImportPlan:
        """Count the chunks of `bundle` by where their vectors come from, writing nothing.

        Uses the same decision as the import, so `to_embed` is what the embedding model
        then receives.

        Raises:
            CorpusImportError: A chunk or a bundle vector is invalid.
        """
        snapshot = build_snapshot(bundle)
        vectors = bundle_vectors(
            embeddings, self._embedder.model, self._embedder.dimension
        )
        items = [
            IndexItem(
                chunk_version_id=chunk.id,
                collection_id=snapshot.collection.id,
                document_id=chunk.document_id,
                embedding_text=chunk.embedding_text,
                embedding_text_sha256=chunk.embedding_text_sha256,
                release_ids=[],
            )
            for chunk in snapshot.chunks
        ]
        await self._index.ensure_collection()
        present = await self._index.existing_ids(
            [item.chunk_version_id for item in items]
        )
        split = split_items(items, present, vectors)
        return ImportPlan(
            chunks=len(items),
            from_bundle=split.from_bundle,
            in_index=len(split.existing),
            to_embed=len(split.to_embed),
            to_embed_tokens=sum(
                estimate_tokens(item.embedding_text) for item in split.to_embed
            ),
        )

    async def _restore_points(
        self, snapshot: CorpusSnapshot, embeddings: BundleEmbeddings, release: Release
    ) -> None:
        """Write back the points of a ready release that the vector index lost.

        Uses the bundle's vectors; points get lost when the collection is dropped or
        rebuilt.
        """
        await self._index.ensure_collection()
        if await self._index.count_release(release.id) == len(snapshot.release_chunks):
            return
        vectors = bundle_vectors(
            embeddings, self._embedder.model, self._embedder.dimension
        )
        items = await self._repository.index_items([release.id])
        await self._writer.write(items, bundled=vectors)

    async def _current_release(self, collection_key: str) -> Release | None:
        collection = await self._repository.get_collection(collection_key)
        if collection is None or collection.current_release_id is None:
            return None
        return await self._repository.get_release(collection.current_release_id)

    async def _build(
        self,
        snapshot: CorpusSnapshot,
        vectors: Mapping[str, Sequence[float]],
        release: Release,
    ) -> None:
        items = await self._repository.index_items([release.id])
        written = await self._writer.write(items, bundled=vectors)
        indexed = await self._index.count_release(release.id)
        expected = len(snapshot.release_chunks)
        if indexed != expected:
            raise CorpusImportError(
                f"release {release.number}: {indexed} points carry the release id, "
                f"expected {expected}; the release stays building"
            )
        stats = snapshot.stats().model_copy(
            update={
                "embeddings_from_bundle": written.embeddings_from_bundle,
                "embeddings_computed": written.embeddings_computed,
                "points_upserted": written.upserted,
                "points_updated": written.updated,
            }
        )
        await self._repository.mark_ready(release.id, stats, self._clock.now())
