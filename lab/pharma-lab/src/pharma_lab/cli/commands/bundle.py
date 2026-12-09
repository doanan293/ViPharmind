from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from pharma_lab.bundle.contract import (
    MAX_CHUNK_CHARS,
    TARGET_CHUNK_CHARS,
    BundleChunking,
    BundleError,
    BundleValidationError,
)
from pharma_lab.bundle.embed import BundleEmbedRequest, embed_bundle
from pharma_lab.bundle.export import ExportRequest, export_bundle
from pharma_lab.bundle.kaggle_embed import KaggleTextEmbeddingBackend
from pharma_lab.bundle.rechunk import RechunkRequest, rechunk_bundle
from pharma_lab.cli.runtime import (
    CommandResult,
    CommandStatus,
    run_handler,
    state_from_context,
)
from pharma_lab.common.config.defaults import (
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
)
from pharma_lab.common.config.enums import Backend
from pharma_lab.common.config.paths import (
    BUNDLE_DIR,
    BUNDLE_EMBED_WORK_DIR,
    RAG_FINAL_DIR,
    SOURCES_DIR,
)
from pharma_lab.common.settings import LabSettings
from pharma_lab.e2e.runs.kaggle.kernel_index import index_bundle
from pharma_lab.models.embedding.service import (
    LocalTextEmbeddingBackend,
    OpenRouterTextEmbeddingBackend,
    TextEmbeddingBackend,
)
from pharma_lab.retrieval.engine.stack import build_qdrant_client

bundle_app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Export, embed and load knowledge bundles.",
)


def invalid_bundle(exc: BundleValidationError) -> ValueError:
    return ValueError("knowledge bundle is invalid: " + "; ".join(exc.problems[:20]))


def export_command(
    *,
    output: Path,
    rag_final_dir: Path = RAG_FINAL_DIR,
    glossary: Path = SOURCES_DIR / "term_glossary.json",
    mappings: Path = SOURCES_DIR / "colloquial_mappings.json",
    force: bool = False,
    target_chars: int = TARGET_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
    enrichment: bool = True,
) -> CommandResult:
    try:
        result = export_bundle(
            ExportRequest(
                rag_final_dir=rag_final_dir,
                glossary_path=glossary,
                mappings_path=mappings,
                output_dir=output,
                force=force,
                chunking=BundleChunking(
                    target_chars=target_chars,
                    max_chars=max_chars,
                    enrichment=enrichment,
                ),
            )
        )
    except BundleValidationError as exc:
        raise invalid_bundle(exc) from exc
    return CommandResult(
        command="bundle export",
        status=CommandStatus.COMPLETE,
        artifact=output,
        details={
            "documents": result.manifest.document_count,
            "sections": len(result.sections),
            "chunks": result.manifest.chunk_count,
            "chunker_version": result.manifest.chunker_version,
            "skipped_sections": list(result.skipped_sections),
        },
    )


@bundle_app.command("export")
def export(
    ctx: typer.Context,
    output: Annotated[
        Path, typer.Option("--output", file_okay=False, resolve_path=True)
    ],
    rag_final_dir: Annotated[Path, typer.Option("--rag-final-dir")] = RAG_FINAL_DIR,
    glossary: Annotated[Path, typer.Option("--glossary")] = SOURCES_DIR
    / "term_glossary.json",
    mappings: Annotated[Path, typer.Option("--mappings")] = SOURCES_DIR
    / "colloquial_mappings.json",
    force: Annotated[bool, typer.Option("--force")] = False,
    target_chars: Annotated[
        int, typer.Option("--target-chars", min=1)
    ] = TARGET_CHUNK_CHARS,
    max_chars: Annotated[int, typer.Option("--max-chars", min=1)] = MAX_CHUNK_CHARS,
    enrichment: Annotated[bool, typer.Option("--enrichment/--no-enrichment")] = True,
) -> None:
    """Write a v2 bundle with its chunks; the chunking switches are research options."""
    run_handler(
        state_from_context(ctx),
        lambda: export_command(
            output=output,
            rag_final_dir=rag_final_dir,
            glossary=glossary,
            mappings=mappings,
            force=force,
            target_chars=target_chars,
            max_chars=max_chars,
            enrichment=enrichment,
        ),
    )


def embed_command(
    *,
    bundle: Path,
    backend: Backend,
    model: str,
    cache: Path | None = None,
    work_dir: Path = BUNDLE_EMBED_WORK_DIR,
    force: bool = False,
    dry_run: bool = False,
    budget_seconds: int = DEFAULT_BUDGET_SECONDS,
    request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    kaggle_account: str | None = None,
    parallel: int | None = None,
    drain: bool = False,
    dimension: int | None = None,
) -> CommandResult:
    if backend is Backend.OPENROUTER and dimension is None:
        raise ValueError("--backend openrouter needs --dimension")
    if backend is not Backend.OPENROUTER and dimension is not None:
        raise ValueError("--dimension applies only to --backend openrouter")
    adapters: dict[Backend, Callable[[], TextEmbeddingBackend]] = {
        Backend.LOCAL: LocalTextEmbeddingBackend,
        Backend.KAGGLE: KaggleTextEmbeddingBackend,
        Backend.OPENROUTER: OpenRouterTextEmbeddingBackend,
    }
    adapter = adapters[backend]()
    try:
        result = embed_bundle(
            BundleEmbedRequest(
                bundle_dir=bundle,
                model=model,
                force=force,
                dry_run=dry_run,
                budget_seconds=budget_seconds,
                request_timeout_seconds=request_timeout_seconds,
                kaggle_account=kaggle_account,
                cache_path=cache,
                work_dir=work_dir,
                parallel=parallel,
                drain=drain,
                dimension=dimension,
            ),
            adapter,
        )
    except BundleValidationError as exc:
        raise invalid_bundle(exc) from exc
    return CommandResult(
        command="bundle embed",
        status=CommandStatus.INCOMPLETE
        if result.incomplete
        else CommandStatus.COMPLETE,
        artifact=bundle,
        details={
            "inputs": result.inputs,
            "vectors": result.vectors,
            "embeddings_file": result.embeddings_file,
            "actions": list(result.actions),
        },
    )


@bundle_app.command("embed")
def embed(
    ctx: typer.Context,
    bundle: Annotated[
        Path, typer.Option("--bundle", file_okay=False, resolve_path=True)
    ],
    backend: Annotated[Backend, typer.Option("--backend")],
    model: Annotated[str, typer.Option("--model")],
    cache: Annotated[Path | None, typer.Option("--cache", dir_okay=False)] = None,
    work_dir: Annotated[Path, typer.Option("--work-dir")] = BUNDLE_EMBED_WORK_DIR,
    force: Annotated[bool, typer.Option("--force")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    budget_seconds: Annotated[
        int, typer.Option("--budget-seconds")
    ] = DEFAULT_BUDGET_SECONDS,
    request_timeout_seconds: Annotated[
        float, typer.Option("--request-timeout-seconds")
    ] = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    kaggle_account: Annotated[
        str | None,
        typer.Option(
            "--kaggle-account",
            help="Kaggle: accN, a comma list (acc1,acc3) or auto (default: every account)",
        ),
    ] = None,
    parallel: Annotated[
        int | None,
        typer.Option(
            "--parallel",
            min=1,
            help="Kaggle shards at once (default: two sessions per account)",
        ),
    ] = None,
    drain: Annotated[
        bool,
        typer.Option(
            "--drain", help="Kaggle: let running kernels finish, start no new one"
        ),
    ] = False,
    dimension: Annotated[
        int | None,
        typer.Option(
            "--dimension",
            min=1,
            help="OpenRouter: the vector size of --model (4096 for qwen/qwen3-embedding-8b)",
        ),
    ] = None,
) -> None:
    """Embed a bundle's chunks; `--backend openrouter` embeds with the production model."""
    run_handler(
        state_from_context(ctx),
        lambda: embed_command(
            bundle=bundle,
            backend=backend,
            model=model,
            cache=cache,
            work_dir=work_dir,
            force=force,
            dry_run=dry_run,
            budget_seconds=budget_seconds,
            request_timeout_seconds=request_timeout_seconds,
            kaggle_account=kaggle_account,
            parallel=parallel,
            drain=drain,
            dimension=dimension,
        ),
    )


def rechunk_command(
    *,
    bundle: Path,
    out: Path,
    collection: str,
    title: str,
    target_chars: int = TARGET_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
    enrichment: bool = True,
) -> CommandResult:
    try:
        manifest = rechunk_bundle(
            RechunkRequest(
                bundle_dir=bundle,
                output_dir=out,
                collection_key=collection,
                collection_title=title,
                target_chars=target_chars,
                max_chars=max_chars,
                enrichment=enrichment,
            )
        )
    except BundleValidationError as exc:
        raise invalid_bundle(exc) from exc
    except BundleError as exc:
        raise ValueError(str(exc)) from exc
    return CommandResult(
        command="bundle rechunk",
        status=CommandStatus.COMPLETE,
        artifact=out,
        details={
            "collection": manifest.collection.key,
            "target_chars": manifest.chunking.target_chars,
            "max_chars": manifest.chunking.max_chars,
            "enrichment": manifest.chunking.enrichment,
            "documents": manifest.document_count,
            "chunks": manifest.chunk_count,
            "chunker_version": manifest.chunker_version,
        },
    )


@bundle_app.command("rechunk")
def rechunk(
    ctx: typer.Context,
    bundle: Annotated[
        Path, typer.Option("--bundle", file_okay=False, resolve_path=True)
    ],
    out: Annotated[Path, typer.Option("--out", file_okay=False, resolve_path=True)],
    collection: Annotated[str, typer.Option("--collection")],
    title: Annotated[str, typer.Option("--title")],
    target_chars: Annotated[
        int, typer.Option("--target-chars", min=1)
    ] = TARGET_CHUNK_CHARS,
    max_chars: Annotated[int, typer.Option("--max-chars", min=1)] = MAX_CHUNK_CHARS,
    enrichment: Annotated[bool, typer.Option("--enrichment/--no-enrichment")] = True,
) -> None:
    """Copy a bundle under another collection and chunking, without vectors: one chunk
    per section with --target-chars 1 (D7), or no chunk enrichment (D2)."""
    run_handler(
        state_from_context(ctx),
        lambda: rechunk_command(
            bundle=bundle,
            out=out,
            collection=collection,
            title=title,
            target_chars=target_chars,
            max_chars=max_chars,
            enrichment=enrichment,
        ),
    )


def load_command(*, bundle: Path, env_file: Path | None = None) -> CommandResult:
    settings = LabSettings(_env_file=env_file) if env_file else LabSettings()
    embedding = settings.retrieval.embedding

    async def _load() -> int:
        client = build_qdrant_client(settings)
        try:
            return await index_bundle(bundle, settings, client)
        finally:
            await client.close()

    try:
        written = asyncio.run(_load())
    except BundleValidationError as exc:
        raise invalid_bundle(exc) from exc
    return CommandResult(
        command="bundle load",
        status=CommandStatus.COMPLETE,
        artifact=bundle,
        details={
            "points": written,
            "model": embedding.model,
            "dimension": embedding.dimension,
            "alias": settings.retrieval.qdrant_collection,
            "qdrant": settings.qdrant.url,
        },
    )


@bundle_app.command("load")
def load(
    ctx: typer.Context,
    bundle: Annotated[
        Path, typer.Option("--bundle", file_okay=False, resolve_path=True)
    ] = BUNDLE_DIR,
    env_file: Annotated[
        Path | None,
        typer.Option(
            "--env-file",
            dir_okay=False,
            help="Env file for LAB_* settings (default: the repository .env)",
        ),
    ] = None,
) -> None:
    """Load a bundle's chunks and the vectors of the configured embedding model into
    the lab's Qdrant (LAB_QDRANT__*, LAB_RETRIEVAL__*), behind the retrieval alias.

    Run `bundle embed` for that model first; the command fails if the bundle has no
    vectors for it. Nothing is embedded here.
    """
    run_handler(
        state_from_context(ctx),
        lambda: load_command(bundle=bundle, env_file=env_file),
    )
