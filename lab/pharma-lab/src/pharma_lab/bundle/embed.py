"""Pre-compute bundle embeddings keyed by sha256(embedding_text) and store them in the bundle."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from pharma_lab.bundle.chunks import iter_document_chunks
from pharma_lab.bundle.contract import (
    BundleManifest,
    KnowledgeBundle,
    model_slug,
)
from pharma_lab.bundle.files import (
    read_bundle,
    write_bundle_embeddings,
)
from pharma_lab.common.config.defaults import (
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
)
from pharma_lab.common.config.paths import (
    BUNDLE_EMBED_WORK_DIR,
    TEXT_EMBEDDING_CACHE_DIR,
)
from pharma_lab.models.cache_paths import text_embedding_cache_path
from pharma_lab.models.embedding.service import (
    TextEmbeddingBackend,
    TextEmbeddingRequest,
    open_text_cache,
)
from pharma_lab.models.embedding.text_embeddings import (
    EmbeddingInput,
    TextEmbeddingCache,
    TextEmbeddingError,
    write_embedding_inputs,
)
from pharma_lab.models.runtime.catalog import require_model


@dataclass(frozen=True)
class BundleEmbedRequest:
    bundle_dir: Path
    model: str
    force: bool = False
    dry_run: bool = False
    budget_seconds: int = DEFAULT_BUDGET_SECONDS
    request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS
    kaggle_account: str | None = None
    cache_path: Path | None = None
    work_dir: Path = BUNDLE_EMBED_WORK_DIR
    parallel: int | None = None
    drain: bool = False
    # Set for a remote model that is not in the catalog (`--backend openrouter`).
    dimension: int | None = None


@dataclass(frozen=True)
class BundleEmbedResult:
    manifest: BundleManifest | None
    inputs: int
    vectors: int
    embeddings_file: str | None
    actions: tuple[str, ...]
    incomplete: bool


def collect_embedding_inputs(bundle: KnowledgeBundle) -> list[EmbeddingInput]:
    unique: dict[str, EmbeddingInput] = {}
    for item in iter_document_chunks(bundle):
        for draft in item.drafts:
            unique.setdefault(
                draft.embedding_text_sha256,
                EmbeddingInput(draft.embedding_text_sha256, draft.embedding_text),
            )
    return [unique[digest] for digest in sorted(unique)]


def embed_bundle(
    request: BundleEmbedRequest, backend: TextEmbeddingBackend
) -> BundleEmbedResult:
    """Fill the cache for the bundle's texts, then stream the model's vectors into it.

    Only the new model's file and the manifest are written; the other models' embedding
    files are neither loaded nor rewritten.
    """
    is_remote = request.dimension is not None
    slug = model_slug(request.model) if is_remote else require_model(request.model).slug
    bundle = read_bundle(request.bundle_dir)
    inputs = collect_embedding_inputs(bundle)
    inputs_path = request.work_dir / slug / "embedding_inputs.jsonl"
    write_embedding_inputs(inputs, inputs_path)
    cache_path = request.cache_path or (
        TEXT_EMBEDDING_CACHE_DIR / f"{slug}.jsonl"
        if is_remote
        else text_embedding_cache_path(request.model)
    )
    stage = backend.run(
        TextEmbeddingRequest(
            inputs_path=inputs_path,
            model=request.model,
            cache_path=cache_path,
            force=request.force,
            dry_run=request.dry_run,
            budget_seconds=request.budget_seconds,
            request_timeout_seconds=request.request_timeout_seconds,
            kaggle_account=request.kaggle_account,
            parallel=request.parallel,
            drain=request.drain,
            dimension=request.dimension,
        )
    )
    if request.dry_run or stage.incomplete or stage.cache_path is None:
        return BundleEmbedResult(
            manifest=None,
            inputs=len(inputs),
            vectors=0,
            embeddings_file=None,
            actions=stage.actions,
            incomplete=stage.incomplete,
        )
    cache = open_text_cache(stage.cache_path, request.model, request.dimension)
    manifest = write_bundle_embeddings(
        request.bundle_dir, request.model, _cached_vectors(cache, inputs)
    )
    return BundleEmbedResult(
        manifest=manifest,
        inputs=len(inputs),
        vectors=len(inputs),
        embeddings_file=f"embeddings/{model_slug(request.model)}.jsonl",
        actions=stage.actions,
        incomplete=False,
    )


def _cached_vectors(
    cache: TextEmbeddingCache, inputs: Sequence[EmbeddingInput]
) -> Iterator[tuple[str, list[float]]]:
    for item in inputs:
        vector = cache.get(item.embedding_text_sha256)
        if vector is None:
            raise TextEmbeddingError(
                f"Embedding cache {cache.path} is missing {item.embedding_text_sha256}"
            )
        yield item.embedding_text_sha256, vector
