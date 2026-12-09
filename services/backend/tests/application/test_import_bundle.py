import asyncio
from collections.abc import Sequence
from functools import partial
from typing import override

import pytest

from pharma_agent.application.corpus.import_bundle import ImportOutcome
from pharma_agent.application.corpus.indexing import IndexCounts, IndexWriter
from pharma_agent.domain.corpus.models import (
    CorpusImportError,
    IndexItem,
    ReleaseStatus,
    build_snapshot,
    estimate_tokens,
)
from pharma_agent.domain.retrieval.ports import RetrievalError
from pharma_agent.infra.corpus.bundle_files import read_bundle_embeddings
from tests.corpus_fixtures import (
    DOSAGE_SECTION,
    FIXTURE_DIR,
    embedding_texts,
    no_bundle_embeddings,
    small_bundle,
    small_bundle_embeddings,
    with_section_text,
)
from tests.corpus_memory import (
    CorpusAdapters,
    InMemoryVectorIndex,
    build_importer,
    index_item,
)
from tests.fakes import (
    FAKE_EMBEDDING_DIMENSION,
    FAKE_EMBEDDING_MODEL,
    NOW,
    FakeEmbedder,
)


def unchanged_bundle_embeddings(_model: str, _dims: int) -> dict[str, list[float]]:
    raise AssertionError("an unchanged bundle must not load its vectors")


async def test_import_takes_vectors_from_the_bundle_then_the_embedder() -> None:
    adapters = CorpusAdapters()
    bundle = small_bundle()
    snapshot = build_snapshot(bundle)
    texts = embedding_texts(snapshot)
    hashes = sorted(texts)
    bundled = hashes[:2]
    shipped = small_bundle_embeddings(FAKE_EMBEDDING_MODEL, FAKE_EMBEDDING_DIMENSION)
    embedder = FakeEmbedder()

    report = await build_importer(adapters, embedder, batch_size=2)(
        bundle,
        embeddings=lambda _model, _dims: {sha: shipped[sha] for sha in bundled},
        publish=False,
    )

    assert (report.outcome, report.published, report.collection_key) == (
        ImportOutcome.IMPORTED,
        False,
        "formulary",
    )
    release = report.release
    assert (release.number, release.status, release.ready_at, release.published_at) == (
        1,
        ReleaseStatus.READY,
        NOW,
        None,
    )
    assert release.stats is not None
    points = len(snapshot.release_chunks)
    assert release.stats.embeddings_from_bundle == len(bundled)
    assert release.stats.embeddings_computed == points - len(bundled)
    assert (release.stats.points_upserted, release.stats.points_updated) == (points, 0)
    assert release.stats.chunks == points
    assert sorted(text for batch in embedder.batches for text in batch) == sorted(
        texts[sha] for sha in hashes[2:]
    )
    assert all(len(batch) <= 2 for batch in embedder.batches)
    assert len(adapters.index.points) == points
    assert all(
        item.release_ids == [release.id] for item, _ in adapters.index.points.values()
    )
    collection = await adapters.repository.get_collection("formulary")
    assert collection is not None and collection.current_release_id is None


async def test_publish_then_same_bundle_is_no_change() -> None:
    adapters = CorpusAdapters()
    embedder = FakeEmbedder()
    first = await build_importer(adapters, embedder)(
        small_bundle(), embeddings=small_bundle_embeddings, publish=True
    )
    assert first.outcome is ImportOutcome.IMPORTED and first.published
    assert first.release.published_at == NOW
    assert embedder.batches == []  # the fixture ships every vector

    again_embedder = FakeEmbedder()
    again = await build_importer(adapters, again_embedder)(
        small_bundle(), embeddings=unchanged_bundle_embeddings, publish=True
    )

    assert again.outcome is ImportOutcome.NO_CHANGE
    assert again.release == first.release
    assert adapters.repository.stage_calls == 1
    # The unchanged import checks the index still holds the release (no vectors read).
    assert adapters.index.ensure_calls == 2
    assert again_embedder.batches == []
    collection = await adapters.repository.get_collection("formulary")
    assert collection is not None and collection.current_release_id == first.release.id


async def test_ready_unpublished_release_is_reused() -> None:
    adapters = CorpusAdapters()
    first = await build_importer(adapters, FakeEmbedder())(
        small_bundle(), embeddings=small_bundle_embeddings, publish=False
    )
    second = await build_importer(adapters, FakeEmbedder())(
        small_bundle(), embeddings=small_bundle_embeddings, publish=True
    )

    assert second.outcome is ImportOutcome.REUSED
    assert second.release.id == first.release.id and second.published
    assert second.release.published_at == NOW
    assert adapters.repository.stage_calls == 1
    assert len(await adapters.repository.list_releases("formulary")) == 1


async def test_failed_embedding_leaves_building_release_and_rerun_resumes() -> None:
    adapters = CorpusAdapters()
    bundle = small_bundle()
    texts = embedding_texts(build_snapshot(bundle))

    with pytest.raises(RetrievalError):
        await build_importer(adapters, FakeEmbedder(fail_on_batch=2), batch_size=2)(
            bundle, embeddings=no_bundle_embeddings, publish=True
        )

    (summary,) = await adapters.repository.list_releases("formulary")
    assert summary.release.status is ReleaseStatus.BUILDING and not summary.current
    # The first batch reached Qdrant before the second one failed.
    assert len(adapters.index.points) == 2

    retry = FakeEmbedder()
    report = await build_importer(adapters, retry, batch_size=2)(
        bundle, embeddings=no_bundle_embeddings, publish=True
    )

    assert report.outcome is ImportOutcome.IMPORTED
    assert report.release.id == summary.release.id
    assert report.release.status is ReleaseStatus.READY and report.published
    assert sum(len(batch) for batch in retry.batches) == len(texts) - 2
    assert report.release.stats is not None
    assert report.release.stats.points_updated == 2
    assert len(await adapters.repository.list_releases("formulary")) == 1


async def test_changed_bundle_adds_release_and_rewrites_release_ids() -> None:
    adapters = CorpusAdapters()
    original = small_bundle()
    first = await build_importer(adapters, FakeEmbedder())(
        original, embeddings=small_bundle_embeddings, publish=True
    )
    edited = with_section_text(original, DOSAGE_SECTION, "Ghi chú liều mới.")
    embedder = FakeEmbedder()

    second = await build_importer(adapters, embedder)(
        edited, embeddings=small_bundle_embeddings, publish=True
    )

    old = build_snapshot(original)
    new = build_snapshot(edited)
    old_ids, new_ids = {c.id for c in old.chunks}, {c.id for c in new.chunks}
    assert second.outcome is ImportOutcome.IMPORTED and second.release.number == 2
    assert second.release.stats is not None
    assert second.release.stats.points_upserted == len(new_ids - old_ids)
    assert second.release.stats.points_updated == len(new_ids & old_ids)
    ids = sorted([first.release.id, second.release.id])
    for chunk_id in new_ids & old_ids:
        assert adapters.index.release_ids_of(chunk_id) == ids
    for chunk_id in new_ids - old_ids:
        assert adapters.index.release_ids_of(chunk_id) == [second.release.id]
    for chunk_id in old_ids - new_ids:
        assert adapters.index.release_ids_of(chunk_id) == [first.release.id]
    new_hashes = set(embedding_texts(new)) - set(embedding_texts(old))
    assert sum(len(batch) for batch in embedder.batches) == len(new_hashes)
    collection = await adapters.repository.get_collection("formulary")
    assert collection is not None and collection.current_release_id == second.release.id


async def test_bundle_vectors_declared_with_other_dims_are_ignored() -> None:
    adapters = CorpusAdapters()
    bundle = small_bundle()
    manifest = bundle.manifest.model_copy(
        update={
            "embeddings": [
                entry.model_copy(update={"dims": 8})
                for entry in bundle.manifest.embeddings
            ]
        }
    )
    report = await build_importer(adapters, FakeEmbedder())(
        bundle,
        embeddings=partial(read_bundle_embeddings, FIXTURE_DIR, manifest),
        publish=False,
    )
    assert report.release.stats is not None
    assert report.release.stats.embeddings_from_bundle == 0
    assert report.release.stats.embeddings_computed == len(
        embedding_texts(build_snapshot(bundle))
    )


async def test_wrong_vector_length_is_rejected_before_any_write() -> None:
    adapters = CorpusAdapters()
    vectors = small_bundle_embeddings(FAKE_EMBEDDING_MODEL, FAKE_EMBEDDING_DIMENSION)
    vectors[next(iter(vectors))] = [0.5]

    with pytest.raises(CorpusImportError, match="dims"):
        await build_importer(adapters, FakeEmbedder())(
            small_bundle(), embeddings=lambda _model, _dims: vectors, publish=True
        )

    assert adapters.repository.stage_calls == 0
    assert adapters.index.ensure_calls == 0


async def test_missing_points_keep_the_release_building() -> None:
    snapshot = build_snapshot(small_bundle())
    adapters = CorpusAdapters(
        index=InMemoryVectorIndex(drop_ids={snapshot.chunks[0].id})
    )

    with pytest.raises(CorpusImportError, match="expected"):
        await build_importer(adapters, FakeEmbedder())(
            small_bundle(), embeddings=small_bundle_embeddings, publish=True
        )

    (summary,) = await adapters.repository.list_releases("formulary")
    assert summary.release.status is ReleaseStatus.BUILDING and not summary.current


class TrackingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.active = 0
        self.peak = 0

    @override
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.01)
        self.active -= 1
        return await super().embed(texts)


async def test_index_writer_respects_the_concurrency_limit() -> None:
    embedder = TrackingEmbedder()
    index = InMemoryVectorIndex()
    items = [index_item(f"text {i}") for i in range(6)]
    writer = IndexWriter(index, embedder, batch_size=1, max_concurrent=2)
    counts = await writer.write(items, bundled={})
    assert counts == IndexCounts(
        upserted=6, updated=0, embeddings_from_bundle=0, embeddings_computed=6
    )
    assert embedder.peak == 2 and len(embedder.batches) == 6
    with pytest.raises(ValueError, match="batch_size"):
        IndexWriter(index, embedder, batch_size=0, max_concurrent=1)


async def test_index_writer_embeds_a_repeated_text_once_per_batch() -> None:
    embedder = FakeEmbedder()
    index = InMemoryVectorIndex()
    items = [index_item("same"), index_item("same"), index_item("other")]
    counts = await IndexWriter(index, embedder, batch_size=3, max_concurrent=1).write(
        items, bundled={}
    )
    assert embedder.batches == [["same", "other"]]
    assert counts.embeddings_computed == 3 and len(index.points) == 3


async def test_index_writer_rejects_a_wrong_dimension() -> None:
    class ShortEmbedder(FakeEmbedder):
        @override
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            return [[0.0] for _ in texts]

    writer = IndexWriter(
        InMemoryVectorIndex(), ShortEmbedder(), batch_size=4, max_concurrent=1
    )
    with pytest.raises(CorpusImportError):
        await writer.write([index_item("x")], bundled={})


async def test_an_unchanged_import_restores_points_lost_from_the_index() -> None:
    # The vector index can lose a release's points (a dropped Qdrant collection); an
    # import of the unchanged bundle must write them back from the bundle's vectors.
    adapters = CorpusAdapters()
    first = await build_importer(adapters, FakeEmbedder())(
        small_bundle(), embeddings=small_bundle_embeddings, publish=True
    )
    expected = len(adapters.index.points)
    adapters.index.points.clear()
    embedder = FakeEmbedder()

    again = await build_importer(adapters, embedder)(
        small_bundle(), embeddings=small_bundle_embeddings, publish=True
    )

    assert again.release.id == first.release.id
    assert len(adapters.index.points) == expected
    assert await adapters.index.count_release(first.release.id) == expected
    assert embedder.batches == []


async def test_a_reused_release_restores_points_lost_from_the_index() -> None:
    adapters = CorpusAdapters()
    first = await build_importer(adapters, FakeEmbedder())(
        small_bundle(), embeddings=small_bundle_embeddings, publish=False
    )
    expected = len(adapters.index.points)
    adapters.index.points.clear()

    second = await build_importer(adapters, FakeEmbedder())(
        small_bundle(), embeddings=small_bundle_embeddings, publish=True
    )

    assert second.outcome is ImportOutcome.REUSED
    assert await adapters.index.count_release(first.release.id) == expected


async def test_a_hand_edited_chunk_is_refused_and_nothing_is_stored() -> None:
    adapters = CorpusAdapters()
    bundle = small_bundle()
    chunk = bundle.chunks[0]
    edited = bundle.model_copy(
        update={
            "chunks": [
                chunk.model_copy(update={"embedding_text": "sửa tay"}),
                *bundle.chunks[1:],
            ]
        }
    )

    with pytest.raises(CorpusImportError, match=f"{chunk.document_key}#1"):
        await build_importer(adapters, FakeEmbedder())(
            edited, embeddings=small_bundle_embeddings, publish=True
        )

    assert adapters.repository.stage_calls == 0
    assert adapters.repository.chunks == {}
    assert adapters.index.ensure_calls == 0


async def test_plan_counts_bundle_index_and_missing() -> None:
    adapters = CorpusAdapters()
    bundle = small_bundle()
    snapshot = build_snapshot(bundle)
    shipped = small_bundle_embeddings(FAKE_EMBEDDING_MODEL, FAKE_EMBEDDING_DIMENSION)
    chunks = sorted(snapshot.chunks, key=lambda chunk: chunk.embedding_text_sha256)
    in_bundle, in_index, missing = chunks[:1], chunks[1:2], chunks[2:3]
    only = chunks[:3]
    bundle = bundle.model_copy(
        update={
            "chunks": [
                record
                for record in bundle.chunks
                if record.chunk_version_id in {chunk.id for chunk in only}
            ]
        }
    )
    snapshot = build_snapshot(bundle)
    await adapters.index.upsert(
        [
            IndexItem(
                chunk_version_id=chunk.id,
                collection_id=snapshot.collection.id,
                document_id=chunk.document_id,
                embedding_text=chunk.embedding_text,
                embedding_text_sha256=chunk.embedding_text_sha256,
                release_ids=[],
            )
            for chunk in in_index
        ],
        {
            chunk.embedding_text_sha256: shipped[chunk.embedding_text_sha256]
            for chunk in in_index
        },
    )
    embedder = FakeEmbedder()
    importer = build_importer(adapters, embedder)

    def embeddings(_model: str, _dims: int) -> dict[str, list[float]]:
        return {
            chunk.embedding_text_sha256: shipped[chunk.embedding_text_sha256]
            for chunk in in_bundle
        }

    plan = await importer.plan(bundle, embeddings=embeddings)

    assert (plan.chunks, plan.from_bundle, plan.in_index, plan.to_embed) == (3, 1, 1, 1)
    assert plan.to_embed_tokens == estimate_tokens(missing[0].embedding_text)
    assert embedder.batches == []

    await importer(bundle, embeddings=embeddings, publish=False)

    assert embedder.batches == [[missing[0].embedding_text]]


async def test_plan_matches_what_the_import_embeds_when_nothing_is_shipped() -> None:
    adapters = CorpusAdapters()
    bundle = small_bundle()
    embedder = FakeEmbedder()
    importer = build_importer(adapters, embedder)

    plan = await importer.plan(bundle, embeddings=no_bundle_embeddings)
    await importer(bundle, embeddings=no_bundle_embeddings, publish=False)

    embedded = [text for batch in embedder.batches for text in batch]
    assert plan.to_embed == len(embedded)
    assert plan.to_embed_tokens == sum(estimate_tokens(text) for text in embedded)


async def test_plan_rejects_a_vector_with_the_wrong_length() -> None:
    importer = build_importer(CorpusAdapters(), FakeEmbedder())

    with pytest.raises(CorpusImportError):
        await importer.plan(small_bundle(), embeddings=lambda _m, _d: {"sha": [1.0]})


def test_tokens_are_estimated_at_three_characters_each_rounded_up() -> None:
    assert [estimate_tokens(text) for text in ("", "a", "abc", "abcd")] == [0, 1, 1, 2]
