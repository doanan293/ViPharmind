from pathlib import Path
from types import SimpleNamespace
from typing import Any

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
from pharma_lab.retrieval.engine.bundle_reader import bundle_chunks, bundle_digest
from pharma_lab.retrieval.engine.load_index import EMBED_BATCH_SIZE, load_index
from pharma_lab.retrieval.engine.qdrant_index import IndexMismatch
from pharma_lab.retrieval.engine.qdrant_retriever import (
    BM25_MODEL_NAME,
    BM25_SPARSE_VECTOR_NAME,
    DENSE_VECTOR_NAME,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
BUNDLE = FIXTURES / "bundles" / "formulary-sample"
MODEL = "fake-embedding-4d"
OLDER_RELEASE = "11111111-1111-5111-8111-111111111111"


class FakeQdrant:
    """Records the writes of `load_index`; `present` maps point ids to release ids."""

    def __init__(
        self,
        *,
        metadata: dict[str, object] | None = None,
        present: dict[str, list[str]] | None = None,
    ) -> None:
        self.metadata = metadata
        self.present = present or {}
        self.created: list[dict[str, Any]] = []
        self.indexes: list[dict[str, Any]] = []
        self.alias_changes: list[Any] = []
        self.upserts: list[list[models.PointStruct]] = []
        self.payload_updates: list[Any] = []

    async def collection_exists(self, collection_name: str) -> bool:
        return self.metadata is not None

    async def create_collection(self, **kwargs: Any) -> None:
        self.created.append(kwargs)
        self.metadata = kwargs["metadata"]

    async def get_collection(self, collection_name: str) -> SimpleNamespace:
        return SimpleNamespace(
            config=SimpleNamespace(metadata=self.metadata),
            payload_schema={index["field_name"]: None for index in self.indexes},
        )

    async def create_payload_index(self, **kwargs: Any) -> None:
        self.indexes.append(kwargs)

    async def get_aliases(self) -> SimpleNamespace:
        return SimpleNamespace(aliases=[])

    async def update_collection_aliases(self, **kwargs: Any) -> None:
        self.alias_changes.extend(kwargs["change_aliases_operations"])

    async def retrieve(self, **kwargs: Any) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(
                id=point_id, payload={"release_ids": self.present[point_id]}
            )
            for point_id in kwargs["ids"]
            if point_id in self.present
        ]

    async def upsert(self, **kwargs: Any) -> None:
        self.upserts.append(list(kwargs["points"]))

    async def batch_update_points(self, **kwargs: Any) -> None:
        self.payload_updates.extend(kwargs["update_operations"])


def _settings() -> LabSettings:
    return LabSettings(
        retrieval=RetrievalSettings(
            embedding=EmbeddingSettings(model=MODEL, dimension=4)
        )
    )


def _vectors(bundle_dir: Path = BUNDLE) -> dict[str, list[float]]:
    bundle = read_bundle(bundle_dir)
    return {
        d.embedding_text_sha256: [0.1, 0.2, 0.3, 0.4] for d in bundle_chunks(bundle)
    }


async def test_load_index_writes_backend_layout() -> None:
    settings = _settings()
    embedding = settings.retrieval.embedding
    bundle = read_bundle(BUNDLE)
    drafts = bundle_chunks(bundle)
    client = FakeQdrant()

    written = await load_index(
        bundle,
        _vectors(),
        client=client,
        model=embedding.model,
        dimension=embedding.dimension,
        alias="chunks_lab",
    )

    assert written == len(drafts)
    (created,) = client.created
    assert created["collection_name"] == "chunks_fake_embedding_4d"
    dense = created["vectors_config"][DENSE_VECTOR_NAME]
    assert (dense.size, dense.distance) == (4, models.Distance.COSINE)
    sparse = created["sparse_vectors_config"][BM25_SPARSE_VECTOR_NAME]
    assert sparse.modifier is models.Modifier.IDF
    assert created["metadata"] == {"embedding_model": MODEL, "dims": 4}
    tenant = next(i for i in client.indexes if i["field_name"] == "collection_id")
    assert tenant["field_schema"].is_tenant is True
    assert tenant["field_schema"].type is models.KeywordIndexType.KEYWORD
    (alias,) = client.alias_changes
    assert alias.create_alias.alias_name == "chunks_lab"
    assert alias.create_alias.collection_name == "chunks_fake_embedding_4d"

    points = [point for batch in client.upserts for point in batch]
    assert all(len(batch) <= EMBED_BATCH_SIZE for batch in client.upserts)
    assert [point.id for point in points] == [str(d.chunk_version_id) for d in drafts]
    release = str(release_id_for_bundle(bundle_digest(bundle)))
    for point, draft in zip(points, drafts, strict=True):
        assert point.payload is not None
        assert point.payload["release_ids"] == [release]
        assert point.payload["collection_id"] == str(collection_id_for("formulary"))
        assert isinstance(point.vector, dict)
        bm25 = point.vector[BM25_SPARSE_VECTOR_NAME]
        assert isinstance(bm25, models.Document)
        assert (bm25.text, bm25.model) == (draft.embedding_text, BM25_MODEL_NAME)
        assert point.vector[DENSE_VECTOR_NAME] == [0.1, 0.2, 0.3, 0.4]


async def test_load_index_adds_its_release_to_points_already_indexed() -> None:
    bundle = read_bundle(BUNDLE)
    drafts = bundle_chunks(bundle)
    kept = str(drafts[0].chunk_version_id)
    client = FakeQdrant(
        metadata={"embedding_model": MODEL, "dims": 4},
        present={kept: [OLDER_RELEASE]},
    )

    written = await load_index(
        bundle, _vectors(), client=client, model=MODEL, dimension=4, alias="a"
    )

    assert written == len(drafts)
    assert client.created == []
    upserted = {point.id for batch in client.upserts for point in batch}
    assert kept not in upserted
    (operation,) = client.payload_updates
    release = str(release_id_for_bundle(bundle_digest(bundle)))
    assert operation.set_payload.payload == {
        "release_ids": sorted([OLDER_RELEASE, release])
    }
    assert operation.set_payload.points == [kept]


async def test_load_index_refuses_a_collection_of_another_model() -> None:
    client = FakeQdrant(metadata={"embedding_model": "other", "dims": 4})

    with pytest.raises(IndexMismatch, match="other"):
        await load_index(
            read_bundle(BUNDLE),
            _vectors(),
            client=client,
            model=MODEL,
            dimension=4,
            alias="a",
        )


async def test_load_index_needs_a_vector_for_every_chunk() -> None:
    with pytest.raises(ValueError, match="no vector"):
        await load_index(
            read_bundle(BUNDLE),
            {},
            client=FakeQdrant(),
            model=MODEL,
            dimension=4,
            alias="a",
        )
