import inspect
import uuid
from collections.abc import Sequence
from types import SimpleNamespace

import pytest
from qdrant_client import models

from pharma_agent.domain.retrieval.models import (
    ChunkRecord,
    Query,
    QueryOrigin,
)
from pharma_agent.domain.retrieval.ports import ChunkKey, RetrievalError
from pharma_agent.domain.retrieval.service import RetrievalConfig, RetrievalService
from pharma_agent.infra.retrieval.llama_cpp_reranker import NoopReranker
from pharma_agent.infra.retrieval.qdrant_adapter import (
    BM25_SPARSE_VECTOR_NAME,
    COLLECTION_ID_KEY,
    DENSE_VECTOR_NAME,
    RELEASE_IDS_KEY,
    QdrantHybridRetriever,
    release_scope_filter,
)
from tests.domain.factories import COLLECTION_ID, RELEASE_ID, chunk_uuid, make_hit
from tests.fakes import FakeEmbedder, fake_vector

OTHER_COLLECTION = uuid.uuid5(uuid.NAMESPACE_URL, "other-collection")
OTHER_RELEASE = uuid.uuid5(uuid.NAMESPACE_URL, "other-release")


def record(
    label: str,
    *,
    release_id: uuid.UUID = RELEASE_ID,
    collection_id: uuid.UUID = COLLECTION_ID,
) -> ChunkRecord:
    hit = make_hit(label, text=f"text {label}")
    fields = hit.model_dump(exclude={"fusion_score", "rerank_score", "matched_queries"})
    return ChunkRecord.model_validate(
        {**fields, "release_id": release_id, "collection_id": collection_id}
    )


class FakeReader:
    def __init__(
        self, releases: dict[uuid.UUID, uuid.UUID], records: Sequence[ChunkRecord]
    ) -> None:
        self.releases = releases
        self.records = list(records)
        self.release_calls: list[list[str]] = []
        self.loaded: list[list[ChunkKey]] = []

    async def current_releases(
        self, collection_keys: Sequence[str]
    ) -> dict[uuid.UUID, uuid.UUID]:
        self.release_calls.append(list(collection_keys))
        return dict(self.releases)

    async def load_chunks(self, keys: Sequence[ChunkKey]) -> list[ChunkRecord]:
        self.loaded.append(list(keys))
        wanted = set(keys)
        return [r for r in self.records if (r.release_id, r.chunk_version_id) in wanted]


def point(
    label: str, score: float, collection_id: uuid.UUID = COLLECTION_ID
) -> SimpleNamespace:
    return SimpleNamespace(
        id=str(chunk_uuid(label)),
        score=score,
        payload={COLLECTION_ID_KEY: str(collection_id)},
    )


class FakeQdrant:
    def __init__(
        self, points: list[SimpleNamespace], metadata: dict[str, object] | None = None
    ) -> None:
        self.points = points
        self.metadata = (
            metadata if metadata is not None else {"embedding_model": "m", "dims": 2}
        )
        self.batch_calls: list[dict[str, object]] = []
        self.collections_read: list[str] = []

    @property
    def requests(self) -> list[models.QueryRequest]:
        """Every query request sent, across batch calls."""
        sent: list[models.QueryRequest] = []
        for call in self.batch_calls:
            requests = call["requests"]
            assert isinstance(requests, list)
            sent.extend(requests)
        return sent

    async def query_batch_points(
        self, collection_name: str, requests: list[models.QueryRequest]
    ) -> list[SimpleNamespace]:
        self.batch_calls.append(
            {"collection_name": collection_name, "requests": requests}
        )
        return [SimpleNamespace(points=self.points) for _ in requests]

    async def get_collection(self, collection_name: str) -> SimpleNamespace:
        self.collections_read.append(collection_name)
        return SimpleNamespace(
            config=SimpleNamespace(
                params=SimpleNamespace(
                    vectors={DENSE_VECTOR_NAME: SimpleNamespace(size=2)}
                ),
                metadata=self.metadata,
            )
        )


def retriever(
    client: FakeQdrant,
    reader: FakeReader,
    embedder: FakeEmbedder | None = None,
) -> QdrantHybridRetriever:
    return QdrantHybridRetriever(
        client,
        embedder if embedder is not None else FakeEmbedder(),
        reader,
        collection="chunks_current",
        scope=["formulary"],
        prefetch_k=7,
        rrf_k=2,
        max_concurrent=2,
    )


def test_release_scope_filter_matches_each_collection_with_its_release() -> None:
    scope = release_scope_filter(
        {COLLECTION_ID: RELEASE_ID, OTHER_COLLECTION: OTHER_RELEASE}
    )
    assert scope.must is None
    branches = scope.should
    assert isinstance(branches, list) and len(branches) == 2
    first = branches[0]
    assert isinstance(first, models.Filter) and isinstance(first.must, list)
    collection, release = first.must
    assert isinstance(collection, models.FieldCondition)
    assert isinstance(release, models.FieldCondition)
    assert (collection.key, release.key) == (COLLECTION_ID_KEY, RELEASE_IDS_KEY)
    assert isinstance(collection.match, models.MatchValue)
    assert collection.match.value == str(COLLECTION_ID)
    assert isinstance(release.match, models.MatchValue)
    assert release.match.value == str(RELEASE_ID)


async def test_hybrid_search_filters_by_release_and_loads_chunks_in_rank_order() -> (
    None
):
    client = FakeQdrant(
        [
            point("c2", 0.9),
            point("c1", 0.5),
            point("gone", 0.4),
            point("stray", 0.3, OTHER_COLLECTION),
        ]
    )
    reader = FakeReader({COLLECTION_ID: RELEASE_ID}, [record("c1"), record("c2")])

    hits = await retriever(client, reader).search_many(
        [Query(text="paracetamol", origin=QueryOrigin.INITIAL)], top_k=5
    )

    assert reader.release_calls == [["formulary"]]
    assert reader.loaded == [
        [
            (RELEASE_ID, chunk_uuid("c2")),
            (RELEASE_ID, chunk_uuid("c1")),
            (RELEASE_ID, chunk_uuid("gone")),
        ]
    ]
    assert [(h.chunk_version_id, h.fusion_score) for h in hits[0]] == [
        (chunk_uuid("c2"), 0.9),
        (chunk_uuid("c1"), 0.5),
    ]
    top = hits[0][0]
    assert top.release_id == RELEASE_ID and top.matched_queries == ["paracetamol"]
    assert top.chunk_text == "text c2"
    assert client.batch_calls[0]["collection_name"] == "chunks_current"
    (request,) = client.requests
    assert request.limit == 5
    assert request.with_payload == [COLLECTION_ID_KEY]
    expected_scope = release_scope_filter({COLLECTION_ID: RELEASE_ID})
    assert request.filter is None
    prefetch = request.prefetch
    assert isinstance(prefetch, list)
    dense, sparse = prefetch
    assert (dense.using, dense.limit, dense.query) == (
        DENSE_VECTOR_NAME,
        7,
        fake_vector("paracetamol"),
    )
    assert dense.filter == expected_scope and sparse.filter == expected_scope
    assert sparse.using == BM25_SPARSE_VECTOR_NAME
    assert isinstance(sparse.query, models.Document)
    assert sparse.query.text == "paracetamol" and sparse.query.model == "Qdrant/bm25"
    assert isinstance(request.query, models.RrfQuery) and request.query.rrf.k == 2


def test_retriever_is_hybrid_only() -> None:
    # Dense-only and BM25-only search are research baselines; they live in pharma-lab.
    assert "mode" not in inspect.signature(QdrantHybridRetriever).parameters


async def test_every_query_is_embedded_once_and_fused_with_bm25() -> None:
    client = FakeQdrant([point("c1", 0.8)])
    embedder = FakeEmbedder()
    reader = FakeReader({COLLECTION_ID: RELEASE_ID}, [record("c1")])
    queries = [
        Query(text="x", origin=QueryOrigin.INITIAL),
        Query(text="y", origin=QueryOrigin.INITIAL),
    ]

    await retriever(client, reader, embedder).search_many(queries, top_k=3)

    assert embedder.batches == [["x", "y"]]
    assert len(client.requests) == 2
    assert all(isinstance(r.query, models.RrfQuery) for r in client.requests)


async def test_search_without_a_current_release_fails_before_querying_qdrant() -> None:
    client = FakeQdrant([point("c1", 0.8)])
    with pytest.raises(RetrievalError, match="no current release"):
        await retriever(client, FakeReader({}, [])).search_many(
            [Query(text="x", origin=QueryOrigin.INITIAL)], top_k=3
        )
    assert client.batch_calls == []


async def test_malformed_point_is_reported_as_retrieval_error() -> None:
    client = FakeQdrant([SimpleNamespace(id="not-a-uuid", score=0.1, payload={})])
    with pytest.raises(RetrievalError, match="qdrant query failed"):
        await retriever(
            client, FakeReader({COLLECTION_ID: RELEASE_ID}, [])
        ).search_many([Query(text="x", origin=QueryOrigin.INITIAL)], top_k=1)


async def test_verify_collection_checks_dimension_and_metadata() -> None:
    reader = FakeReader({}, [])
    client = FakeQdrant([])
    await retriever(client, reader).verify_collection(embedding_model="m", dimension=2)
    assert client.collections_read == ["chunks_current"]
    with pytest.raises(RetrievalError, match="metadata"):
        await retriever(FakeQdrant([]), reader).verify_collection(
            embedding_model="m", dimension=2560
        )
    with pytest.raises(RetrievalError, match="dimension 2 != configured 3"):
        await retriever(
            FakeQdrant([], metadata={"embedding_model": "m", "dims": 3}), reader
        ).verify_collection(embedding_model="m", dimension=3)
    with pytest.raises(RetrievalError, match="metadata"):
        await retriever(
            FakeQdrant([], metadata={"embedding_model": "other", "dims": 2}), reader
        ).verify_collection(embedding_model="m", dimension=2)


async def test_verify_corpus_requires_a_current_release_for_every_scoped_collection() -> (
    None
):
    ready = FakeReader({COLLECTION_ID: RELEASE_ID}, [])
    await retriever(FakeQdrant([]), ready).verify_corpus(
        embedding_model="m", dimension=2
    )
    assert ready.release_calls == [["formulary"]]
    with pytest.raises(RetrievalError, match="0 of 1 collections"):
        await retriever(FakeQdrant([]), FakeReader({}, [])).verify_corpus(
            embedding_model="m", dimension=2
        )
    with pytest.raises(RetrievalError, match="metadata"):
        await retriever(FakeQdrant([], metadata={}), ready).verify_corpus(
            embedding_model="m", dimension=2
        )


async def test_a_given_scope_replaces_the_configured_collections() -> None:
    client = FakeQdrant([point("c1", 0.5)])
    reader = FakeReader({COLLECTION_ID: RELEASE_ID}, [record("c1")])

    hits = await retriever(client, reader).search_many(
        [Query(text="q", origin=QueryOrigin.INITIAL)],
        top_k=5,
        scope={COLLECTION_ID: RELEASE_ID},
    )

    assert reader.release_calls == []
    assert [h.chunk_version_id for h in hits[0]] == [chunk_uuid("c1")]
    prefetch = client.requests[0].prefetch
    assert isinstance(prefetch, list)
    assert prefetch[0].filter == release_scope_filter({COLLECTION_ID: RELEASE_ID})


async def test_an_empty_scope_queries_nothing() -> None:
    client = FakeQdrant([point("c1", 0.5)])
    reader = FakeReader({COLLECTION_ID: RELEASE_ID}, [record("c1")])

    hits = await retriever(client, reader).search_many(
        [Query(text="q", origin=QueryOrigin.INITIAL)], top_k=5, scope={}
    )

    assert hits == [[]]
    assert client.batch_calls == [] and reader.release_calls == []


async def test_three_queries_make_one_qdrant_call_filtered_only_in_the_prefetches() -> (
    None
):
    client = FakeQdrant([point("c1", 0.8)])
    reader = FakeReader({COLLECTION_ID: RELEASE_ID}, [record("c1")])
    queries = [Query(text=t, origin=QueryOrigin.INITIAL) for t in ("x", "y", "z")]

    hits = await retriever(client, reader).search_many(queries, top_k=3)

    assert [len(h) for h in hits] == [1, 1, 1]
    assert len(client.batch_calls) == 1
    call = client.batch_calls[0]
    assert call["collection_name"] == "chunks_current"
    requests = call["requests"]
    assert isinstance(requests, list) and len(requests) == 3
    expected_scope = release_scope_filter({COLLECTION_ID: RELEASE_ID})
    for request in requests:
        assert isinstance(request, models.QueryRequest)
        assert request.filter is None
        assert isinstance(request.prefetch, list)
        assert [p.filter for p in request.prefetch] == [expected_scope] * 2


async def test_only_the_capped_candidate_pool_is_loaded_from_postgres() -> None:
    labels = [f"c{i}" for i in range(6)]
    client = FakeQdrant([point(label, 1.0 - i / 10) for i, label in enumerate(labels)])
    reader = FakeReader(
        {COLLECTION_ID: RELEASE_ID}, [record(label) for label in labels]
    )
    service = RetrievalService(
        retriever(client, reader),
        NoopReranker(),
        RetrievalConfig(candidate_k=6, rerank_top_n=2, rerank_candidates=2),
    )
    queries = [Query(text=t, origin=QueryOrigin.INITIAL) for t in ("x", "y", "z")]

    result = await service.search(queries, "x")

    assert result.succeeded
    assert [len(keys) for keys in reader.loaded] == [2]
    assert reader.loaded[0] == [
        (RELEASE_ID, chunk_uuid("c0")),
        (RELEASE_ID, chunk_uuid("c1")),
    ]
