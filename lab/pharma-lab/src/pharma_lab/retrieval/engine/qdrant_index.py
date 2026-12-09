"""Qdrant writes for the lab index, copied from the backend's `qdrant_index` (spec C §8.3).

One physical collection per embedding model (`chunks_<model_slug>`), partitioned by the
`collection_id` payload (tenant index), with `release_ids` listing the non-retired releases that
contain each chunk version. Payloads carry no text; BM25 vectors are inferred by the Qdrant
server from `models.Document`. The lab never retires releases, so the backend's delete and
count methods are left out, and `existing_release_ids` replaces `existing_ids` so a load
keeps the releases a point already lists.
"""

import itertools
import uuid
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict
from qdrant_client import AsyncQdrantClient, models

from pharma_lab.bundle.contract import model_slug
from pharma_lab.retrieval.engine.qdrant_retriever import (
    BM25_MODEL_NAME,
    BM25_SPARSE_VECTOR_NAME,
    DENSE_VECTOR_NAME,
)

CURRENT_ALIAS = "chunks_current"
IDS_PER_REQUEST = 500
POINTS_PER_UPSERT = 256
OPERATIONS_PER_BATCH = 100
TENANT_FIELD = "collection_id"
KEYWORD_PAYLOAD_FIELDS = ("release_ids", "document_id")


class IndexMismatch(Exception):
    """The vector index does not match the configured embedding model or dimension."""

    code = "CORPUS_INDEX_MISMATCH"


class IndexItem(BaseModel):
    """What the vector index stores for one chunk version; payload carries no text."""

    model_config = ConfigDict(frozen=True)

    chunk_version_id: uuid.UUID
    collection_id: uuid.UUID
    document_id: uuid.UUID
    embedding_text: str
    embedding_text_sha256: str
    release_ids: list[uuid.UUID]


def physical_collection_name(model: str) -> str:
    """The Qdrant collection that holds vectors of embedding `model`."""
    return f"chunks_{model_slug(model)}"


def point_payload(item: IndexItem) -> dict[str, object]:
    """The routing payload of one point; it carries no text."""
    return {
        "collection_id": str(item.collection_id),
        "release_ids": [str(release_id) for release_id in item.release_ids],
        "document_id": str(item.document_id),
    }


class QdrantVectorIndex:
    """VectorIndex over one Qdrant collection per embedding model."""

    def __init__(
        self,
        client: AsyncQdrantClient,
        *,
        model: str,
        dimension: int,
        alias: str = CURRENT_ALIAS,
        on_disk_vectors: bool = False,
    ) -> None:
        """Index vectors of `model` with `dimension` values behind `alias`.

        `on_disk_vectors` keeps dense vectors on disk when the collection is created.
        """
        self._client = client
        # Dense vectors on disk (memory-mapped) when RAM is short, e.g. a small cloud tier.
        self._on_disk_vectors = on_disk_vectors
        self._model = model
        self._dimension = dimension
        self.collection_name = physical_collection_name(model)
        # Retrieval reads this alias (P3: settings.retrieval.qdrant_collection); the E2E
        # server uses its own alias so it never touches the dev index.
        self.alias = alias

    async def ensure_collection(self) -> str:
        """Create the collection or check its metadata, then payload indexes and alias.

        Returns the physical collection name.

        Raises:
            IndexMismatch: When an existing collection was built for another model or
                dimension.
        """
        if await self._client.collection_exists(self.collection_name):
            await self._verify_metadata()
        else:
            await self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config={
                    DENSE_VECTOR_NAME: models.VectorParams(
                        size=self._dimension,
                        distance=models.Distance.COSINE,
                        on_disk=self._on_disk_vectors,
                    )
                },
                sparse_vectors_config={
                    BM25_SPARSE_VECTOR_NAME: models.SparseVectorParams(
                        modifier=models.Modifier.IDF
                    )
                },
                metadata={"embedding_model": self._model, "dims": self._dimension},
            )
        await self._ensure_payload_indexes()
        await self._ensure_alias()
        return self.collection_name

    async def existing_release_ids(
        self, ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[str]]:
        """The `release_ids` payload of the ids among `ids` that already have a point."""
        found: dict[uuid.UUID, list[str]] = {}
        for batch in itertools.batched(ids, IDS_PER_REQUEST):
            records = await self._client.retrieve(
                collection_name=self.collection_name,
                ids=[str(point_id) for point_id in batch],
                with_payload=["release_ids"],
                with_vectors=False,
            )
            for record in records:
                payload = record.payload or {}
                found[uuid.UUID(str(record.id))] = [
                    str(release_id) for release_id in payload.get("release_ids", [])
                ]
        return found

    async def upsert(
        self, items: Sequence[IndexItem], vectors: Mapping[str, Sequence[float]]
    ) -> None:
        """Write a point per item, its vector looked up by `embedding_text_sha256`.

        Raises:
            ValueError: When `vectors` has no vector for an item.
            IndexMismatch: When a vector has the wrong dimension.
        """
        for batch in itertools.batched(items, POINTS_PER_UPSERT):
            points: list[models.PointStruct] = []
            for item in batch:
                vector = vectors.get(item.embedding_text_sha256)
                if vector is None:
                    raise ValueError(
                        f"no vector for embedding_text_sha256 {item.embedding_text_sha256}"
                    )
                if len(vector) != self._dimension:
                    raise IndexMismatch(
                        f"vector dimension {len(vector)} != {self._dimension} "
                        f"for {self.collection_name}"
                    )
                points.append(
                    models.PointStruct(
                        id=str(item.chunk_version_id),
                        vector={
                            DENSE_VECTOR_NAME: list(vector),
                            BM25_SPARSE_VECTOR_NAME: models.Document(
                                text=item.embedding_text, model=BM25_MODEL_NAME
                            ),
                        },
                        payload=point_payload(item),
                    )
                )
            await self._client.upsert(
                collection_name=self.collection_name, points=points, wait=True
            )

    async def set_release_ids(self, items: Sequence[IndexItem]) -> None:
        """Replace each item's `release_ids` payload with the item's releases."""
        groups: dict[tuple[str, ...], list[models.ExtendedPointId]] = {}
        for item in items:
            key = tuple(str(release_id) for release_id in item.release_ids)
            groups.setdefault(key, []).append(str(item.chunk_version_id))
        operations: list[models.SetPayloadOperation] = [
            models.SetPayloadOperation(
                set_payload=models.SetPayload(
                    payload={"release_ids": list(release_ids)}, points=list(batch)
                )
            )
            for release_ids, point_ids in groups.items()
            for batch in itertools.batched(point_ids, IDS_PER_REQUEST)
        ]
        for batch in itertools.batched(operations, OPERATIONS_PER_BATCH):
            await self._client.batch_update_points(
                collection_name=self.collection_name,
                update_operations=list(batch),
                wait=True,
            )

    async def _verify_metadata(self) -> None:
        info = await self._client.get_collection(self.collection_name)
        metadata = info.config.metadata or {}
        if (
            metadata.get("embedding_model") != self._model
            or metadata.get("dims") != self._dimension
        ):
            raise IndexMismatch(
                f"collection {self.collection_name} has metadata {metadata}, expected "
                f"embedding_model={self._model} dims={self._dimension}"
            )

    async def _ensure_payload_indexes(self) -> None:
        info = await self._client.get_collection(self.collection_name)
        existing = set(info.payload_schema)
        if TENANT_FIELD not in existing:
            await self._client.create_payload_index(
                collection_name=self.collection_name,
                field_name=TENANT_FIELD,
                field_schema=models.KeywordIndexParams(
                    type=models.KeywordIndexType.KEYWORD, is_tenant=True
                ),
                wait=True,
            )
        for field in KEYWORD_PAYLOAD_FIELDS:
            if field not in existing:
                await self._client.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                    wait=True,
                )

    async def _ensure_alias(self) -> None:
        aliases = (await self._client.get_aliases()).aliases
        if any(alias.alias_name == self.alias for alias in aliases):
            return
        await self._client.update_collection_aliases(
            change_aliases_operations=[
                models.CreateAliasOperation(
                    create_alias=models.CreateAlias(
                        collection_name=self.collection_name, alias_name=self.alias
                    )
                )
            ]
        )
