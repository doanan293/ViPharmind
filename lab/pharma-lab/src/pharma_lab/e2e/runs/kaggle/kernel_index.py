"""Load the corpus bundle into the kernel's Qdrant, from the bundle's own vectors.

Usage: python -m pharma_lab.e2e.runs.kaggle.kernel_index BUNDLE

It runs in the kernel's venv with the `LAB_*` environment, after Qdrant is up and before
the harness starts. Nothing is embedded: the vectors of the configured embedding model
come from the bundle.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from pharma_lab.bundle.files import read_bundle, read_bundle_embeddings
from pharma_lab.common.settings import LabSettings
from pharma_lab.retrieval.engine.load_index import load_index
from pharma_lab.retrieval.engine.stack import build_qdrant_client


async def index_bundle(directory: Path, settings: LabSettings, client: Any) -> int:
    """Write every chunk of the bundle at `directory` to the collection behind the
    retrieval alias; returns the number of points.

    Raises:
        BundleValidationError: When the bundle is invalid.
        ValueError: When the bundle holds no vectors of the configured embedding model.
    """
    embedding = settings.retrieval.embedding
    bundle = read_bundle(directory)
    vectors = read_bundle_embeddings(
        directory, bundle.manifest, embedding.model, embedding.dimension
    )
    if not vectors:
        raise ValueError(
            f"the bundle has no {embedding.dimension}-dimension vectors of {embedding.model}"
        )
    return await load_index(
        bundle,
        vectors,
        client=client,
        model=embedding.model,
        dimension=embedding.dimension,
        alias=settings.retrieval.qdrant_collection,
        on_disk_vectors=settings.qdrant.on_disk_vectors,
    )


async def _main(directory: Path) -> None:
    settings = LabSettings()
    client = build_qdrant_client(settings)
    try:
        written = await index_bundle(directory, settings, client)
    finally:
        await client.close()
    print(f"[e2e] indexed {written} chunks", flush=True)


if __name__ == "__main__":
    asyncio.run(_main(Path(sys.argv[1])))
