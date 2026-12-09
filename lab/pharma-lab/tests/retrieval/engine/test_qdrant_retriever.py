import uuid
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from qdrant_client import models

from pharma_lab.bundle.chunker import collection_id_for
from pharma_lab.bundle.files import read_bundle
from pharma_lab.common.identity import release_id_for_bundle
from pharma_lab.common.settings import (
    EmbeddingSettings,
    LabSettings,
    RetrievalSettings,
)
from pharma_lab.retrieval.engine.bundle_reader import (
    BundleCorpusReader,
    bundle_chunks,
    bundle_digest,
)
from pharma_lab.retrieval.engine.models import Query, QueryOrigin
from pharma_lab.retrieval.engine.ports import RetrievalError
from pharma_lab.retrieval.engine.qdrant_retriever import (
    BM25_MODEL_NAME,
    BM25_SPARSE_VECTOR_NAME,
    COLLECTION_ID_KEY,
    DENSE_VECTOR_NAME,
    RELEASE_IDS_KEY,
    OpenAiEmbedder,
    retriever_from_settings,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
BUNDLE = FIXTURES / "bundles" / "formulary-sample"
FORMULARY = collection_id_for("formulary")


class FakeEmbedder:
    model = "fake-embedding-4d"
    dimension = 4

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[0.25, 0.5, 0.75, 1.0] for _ in texts]


class FakeQdrant:
    def __init__(self, points: list[SimpleNamespace]) -> None:
        self.points = points
        self.query_calls: list[dict[str, Any]] = []

    async def query_points(self, **kwargs: Any) -> SimpleNamespace:
        self.query_calls.append(kwargs)
        return SimpleNamespace(points=self.points)


def point(
    chunk_id: uuid.UUID, score: float, collection: uuid.UUID = FORMULARY
) -> SimpleNamespace:
    return SimpleNamespace(
        id=str(chunk_id), score=score, payload={COLLECTION_ID_KEY: str(collection)}
    )


def _settings(
    mode: Literal["hybrid", "dense", "bm25"], *, prefetch_k: int = 50, rrf_k: int = 2
) -> LabSettings:
    return LabSettings(
        retrieval=RetrievalSettings(
            mode=mode,
            prefetch_k=prefetch_k,
            rrf_k=rrf_k,
            qdrant_collection="chunks_lab",
            embedding=EmbeddingSettings(model="fake-embedding-4d", dimension=4),
        )
    )


def _query(text: str = "liều paracetamol") -> Query:
    return Query(text=text, origin=QueryOrigin.INITIAL)


async def test_hybrid_query_uses_rrf_k_and_prefetch() -> None:
    bundle = read_bundle(BUNDLE)
    drafts = bundle_chunks(bundle)
    client = FakeQdrant([point(drafts[1].chunk_version_id, 0.9)])
    retriever = retriever_from_settings(
        _settings("hybrid", prefetch_k=33, rrf_k=7),
        client,
        FakeEmbedder(),
        BundleCorpusReader(bundle),
    )

    (hits,) = await retriever.search_many([_query()], 20)

    (call,) = client.query_calls
    assert call["collection_name"] == "chunks_lab"
    assert call["limit"] == 20
    assert isinstance(call["query"], models.RrfQuery)
    assert call["query"].rrf.k == 7
    dense, bm25 = call["prefetch"]
    assert (dense.using, dense.limit) == (DENSE_VECTOR_NAME, 33)
    assert dense.query == [0.25, 0.5, 0.75, 1.0]
    assert (bm25.using, bm25.limit) == (BM25_SPARSE_VECTOR_NAME, 33)
    assert bm25.query == models.Document(text="liều paracetamol", model=BM25_MODEL_NAME)
    release = str(release_id_for_bundle(bundle_digest(bundle)))
    (branch,) = call["query_filter"].should
    assert [(c.key, c.match.value) for c in branch.must] == [
        (COLLECTION_ID_KEY, str(FORMULARY)),
        (RELEASE_IDS_KEY, release),
    ]
    assert [(h.chunk_version_id, h.fusion_score) for h in hits] == [
        (drafts[1].chunk_version_id, 0.9)
    ]
    assert hits[0].embedding_text == drafts[1].embedding_text
    assert hits[0].matched_queries == ["liều paracetamol"]


async def test_bm25_query_never_embeds() -> None:
    bundle = read_bundle(BUNDLE)
    drafts = bundle_chunks(bundle)
    client = FakeQdrant(
        [
            point(drafts[0].chunk_version_id, 3.0),
            point(drafts[2].chunk_version_id, 2.0),
            point(drafts[3].chunk_version_id, 1.0, collection=uuid.uuid4()),
        ]
    )
    embedder = FakeEmbedder()
    retriever = retriever_from_settings(
        _settings("bm25"), client, embedder, BundleCorpusReader(bundle)
    )

    (hits,) = await retriever.search_many([_query()], 5)

    assert embedder.calls == []
    (call,) = client.query_calls
    assert call["using"] == BM25_SPARSE_VECTOR_NAME
    assert [h.chunk_version_id for h in hits] == [
        drafts[0].chunk_version_id,
        drafts[2].chunk_version_id,
    ]


async def test_dense_query_searches_the_dense_vector() -> None:
    bundle = read_bundle(BUNDLE)
    client = FakeQdrant([])
    embedder = FakeEmbedder()
    retriever = retriever_from_settings(
        _settings("dense"), client, embedder, BundleCorpusReader(bundle)
    )

    assert await retriever.search_many([_query("a"), _query("b")], 3) == [[], []]
    assert embedder.calls == [["a", "b"]]
    assert [call["using"] for call in client.query_calls] == [DENSE_VECTOR_NAME] * 2


async def test_search_fails_when_the_bundle_is_not_in_scope() -> None:
    bundle = read_bundle(BUNDLE)
    settings = _settings("bm25")
    settings.retrieval.collections = ["leaflets"]
    retriever = retriever_from_settings(
        settings, FakeQdrant([]), FakeEmbedder(), BundleCorpusReader(bundle)
    )

    with pytest.raises(RetrievalError, match="no current release"):
        await retriever.search_many([_query()], 3)


async def test_openai_embedder_keeps_input_order_and_checks_dimension() -> None:
    class Embeddings:
        def __init__(self, dimension: int) -> None:
            self.dimension = dimension

        async def create(self, *, model: str, input: list[str]) -> SimpleNamespace:
            data = [
                SimpleNamespace(index=i, embedding=[float(i)] * self.dimension)
                for i in range(len(input))
            ]
            return SimpleNamespace(data=list(reversed(data)))

    good = OpenAiEmbedder(
        SimpleNamespace(embeddings=Embeddings(4)), model="m", dimension=4
    )
    assert await good.embed(["a", "b"]) == [[0.0] * 4, [1.0] * 4]
    bad = OpenAiEmbedder(
        SimpleNamespace(embeddings=Embeddings(3)), model="m", dimension=4
    )
    with pytest.raises(RetrievalError, match="dimension"):
        await bad.embed(["a"])
