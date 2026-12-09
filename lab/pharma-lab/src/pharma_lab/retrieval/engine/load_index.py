"""Fill a Qdrant collection from a bundle and its vectors, as a backend import does.

It follows the backend's `QdrantVectorIndex` plus `IndexWriter` with the backend's default
batch sizes (`embed_batch_size` 32, one batch at a time). Every vector comes from the
bundle, so nothing is embedded here. The release is the bundle's own
(`release_id_for_bundle`); a point that already exists keeps the releases it lists and
gains this one.
"""

import itertools
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from pharma_lab.bundle.chunker import collection_id_for, document_id_for
from pharma_lab.bundle.contract import KnowledgeBundle
from pharma_lab.common.identity import release_id_for_bundle
from pharma_lab.retrieval.engine.bundle_reader import bundle_chunks, bundle_digest
from pharma_lab.retrieval.engine.qdrant_index import IndexItem, QdrantVectorIndex

# The backend's default `corpus.embed_batch_size`: points per upsert of one import.
EMBED_BATCH_SIZE = 32


def index_items(bundle: KnowledgeBundle, release_id: uuid.UUID) -> list[IndexItem]:
    """One index item per chunk of `bundle`, each in release `release_id` only."""
    collection_id = collection_id_for(bundle.manifest.collection.key)
    return [
        IndexItem(
            chunk_version_id=draft.chunk_version_id,
            collection_id=collection_id,
            document_id=document_id_for(collection_id, draft.document_key),
            embedding_text=draft.embedding_text,
            embedding_text_sha256=draft.embedding_text_sha256,
            release_ids=[release_id],
        )
        for draft in bundle_chunks(bundle)
    ]


async def load_index(
    bundle: KnowledgeBundle,
    vectors: Mapping[str, Sequence[float]],
    *,
    client: Any,
    model: str,
    dimension: int,
    alias: str,
    on_disk_vectors: bool = False,
) -> int:
    """Write every chunk of `bundle` to the collection of `model` behind `alias`.

    `client` is an `AsyncQdrantClient` (typed `Any`, as in the retriever, so tests pass
    a fake). `vectors` maps embedding_text_sha256 to the vector of `model`, e.g. from
    `read_bundle_embeddings`. Returns the number of points written or updated.

    Raises:
        ValueError: When `vectors` has no vector for a chunk.
        IndexMismatch: When the collection was built for another model or dimension,
            or a vector has the wrong dimension.
    """
    release_id = release_id_for_bundle(bundle_digest(bundle))
    items = index_items(bundle, release_id)
    index = QdrantVectorIndex(
        client,
        model=model,
        dimension=dimension,
        alias=alias,
        on_disk_vectors=on_disk_vectors,
    )
    await index.ensure_collection()
    present = await index.existing_release_ids(
        [item.chunk_version_id for item in items]
    )
    new = [item for item in items if item.chunk_version_id not in present]
    for batch in itertools.batched(new, EMBED_BATCH_SIZE):
        await index.upsert(batch, vectors)
    existing = [
        item.model_copy(
            update={
                "release_ids": sorted(
                    {*map(uuid.UUID, present[item.chunk_version_id]), release_id},
                    key=str,
                )
            }
        )
        for item in items
        if item.chunk_version_id in present
    ]
    if existing:
        await index.set_release_ids(existing)
    return len(items)
