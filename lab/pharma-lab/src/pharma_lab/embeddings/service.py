"""Run text embedding for bundle inputs locally (llama.cpp), on Kaggle or through OpenRouter."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from openai import AsyncOpenAI

from pharma_lab.cache.text_embeddings import (
    EmbeddingInput,
    TextEmbeddingCache,
    TextEmbeddingError,
    embed_missing,
    read_embedding_inputs,
    write_embedding_inputs,
)
from pharma_lab.config.environment import PROJECT_ENV_FILE, parse_env_file
from pharma_lab.config.paths import GGUF_ROOT, LOCAL_MODELS_COMPOSE_FILES, WORK_DIR
from pharma_lab.integrations.kaggle.job_lock import kaggle_job_lock
from pharma_lab.models.llm.client import build_async_openai
from pharma_lab.runtime.catalog import ModelKind, require_model
from pharma_lab.runtime.client import LlamaCppClient
from pharma_lab.runtime.compose import LlamaCppComposeManager, resolve_server


@dataclass(frozen=True)
class TextEmbeddingRequest:
    inputs_path: Path
    model: str
    cache_path: Path
    force: bool
    dry_run: bool
    budget_seconds: int
    request_timeout_seconds: float
    kaggle_account: str | None = None
    # Kaggle shards at once (default: two sessions per account) and finish-then-stop.
    parallel: int | None = None
    drain: bool = False
    # The vector size of a remote model that is not in the catalog (OpenRouter).
    dimension: int | None = None


@dataclass(frozen=True)
class TextEmbeddingResult:
    cache_path: Path | None
    actions: tuple[str, ...]
    incomplete: bool = False
    quota: tuple[str, ...] = ()


class TextEmbeddingBackend(Protocol):
    def run(self, request: TextEmbeddingRequest) -> TextEmbeddingResult: ...


# A remote model has no weights file to digest; its cache records carry this marker.
REMOTE_MODEL_SHA256 = "remote:openrouter"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_KEY_VARIABLE = "OPENROUTER_API_KEY"
# Texts per request and requests in flight; the openai SDK retries failed requests.
OPENROUTER_BATCH_SIZE = 32
OPENROUTER_CONCURRENCY = 4
OPENROUTER_TIMEOUT_SECONDS = 120.0
OPENROUTER_MAX_RETRIES = 4


def open_text_cache(
    path: Path, model: str, dimension: int | None = None
) -> TextEmbeddingCache:
    """The text-embedding cache of `model`: a catalog model, or a remote one with `dimension`."""
    if dimension is not None:
        return TextEmbeddingCache(
            path, model=model, model_sha256=REMOTE_MODEL_SHA256, vector_dim=dimension
        )
    spec = require_model(model)
    if spec.kind is not ModelKind.EMBEDDING or spec.vector_dimension is None:
        raise ValueError(f"--model must select an embedding model: {model}")
    return TextEmbeddingCache(
        path, model=model, model_sha256=spec.sha256, vector_dim=spec.vector_dimension
    )


class LocalTextEmbeddingBackend:
    def __init__(
        self,
        *,
        compose_files: Sequence[Path] = LOCAL_MODELS_COMPOSE_FILES,
        gguf_root: Path = GGUF_ROOT,
        server_mode: str = "compose",
        server_urls: Sequence[str] = (),
    ) -> None:
        self.compose_files = compose_files
        self.gguf_root = gguf_root
        self.server_mode = server_mode
        self.server_urls = list(server_urls)

    def run(self, request: TextEmbeddingRequest) -> TextEmbeddingResult:
        spec = require_model(request.model)
        if request.dry_run:
            open_text_cache(request.cache_path, request.model)
            return TextEmbeddingResult(None, ("dry-run",))
        if request.force:
            request.cache_path.unlink(missing_ok=True)
        cache = open_text_cache(request.cache_path, request.model)
        inputs = read_embedding_inputs(request.inputs_path)
        if not cache.missing(inputs):
            return TextEmbeddingResult(request.cache_path, ("cached",))
        endpoints = resolve_server(
            self.server_mode,
            self.server_urls,
            spec,
            LlamaCppComposeManager(self.compose_files),
            self.gguf_root,
        )
        run = embed_missing(
            inputs,
            cache,
            [
                LlamaCppClient(endpoint, timeout=request.request_timeout_seconds)
                for endpoint in endpoints
            ],
            batch_size=spec.local_request_batch_size,
        )
        return TextEmbeddingResult(
            request.cache_path,
            (f"cached={run.cached}", f"embedded={run.embedded}"),
            incomplete=run.stopped_early,
        )


class KaggleTextEmbeddingBackend:
    def run(self, request: TextEmbeddingRequest) -> TextEmbeddingResult:
        with kaggle_job_lock(request.cache_path):
            return self._run_unlocked(request)

    @staticmethod
    def _run_unlocked(request: TextEmbeddingRequest) -> TextEmbeddingResult:
        from pharma_lab.embeddings.shards import (
            TextEmbeddingShardAdapter,
            seconds_per_character,
        )
        from pharma_lab.integrations.kaggle.auto_profile import (
            ensure_runtime_profile,
        )
        from pharma_lab.integrations.kaggle.job_registry import shared_registry
        from pharma_lab.integrations.kaggle.models import StageName
        from pharma_lab.integrations.kaggle.scheduler import (
            SchedulerSettings,
            run_shards,
            shard_margin_seconds,
        )
        from pharma_lab.integrations.kaggle.service import (
            resolve_session_contexts,
            run_kaggle_stage,
        )
        from pharma_lab.integrations.kaggle.shards import plan_shards

        spec = require_model(request.model)
        # Kaggle GPU time is the scarce resource: send only texts the cache lacks.
        missing = open_text_cache(request.cache_path, request.model).missing(
            read_embedding_inputs(request.inputs_path)
        )
        if not missing and not request.force:
            return TextEmbeddingResult(request.cache_path, ("cached",))
        work_dir = WORK_DIR / "kaggle-text-embeddings" / spec.slug
        inputs_path = request.inputs_path
        if not request.force:
            inputs_path = work_dir / "missing_inputs.jsonl"
            write_embedding_inputs(missing, inputs_path)
        contexts = resolve_session_contexts(request.kaggle_account or "auto")
        first = contexts[0].profile
        resolution = ensure_runtime_profile(
            workload="corpus-embed",
            benchmark_stage=StageName.CORPUS_EMBED_BENCHMARK.value,
            model=request.model,
            input_path=inputs_path,
            gguf_root=GGUF_ROOT,
            budget_seconds=request.budget_seconds,
            dry_run=request.dry_run,
            force=request.force,
            # `acc1,acc3` is not an account name: the runtime profile is account-neutral.
            kaggle_account=first.name if first is not None else None,
        )
        if resolution.profile is None:
            return TextEmbeddingResult(
                None, (f"profile={resolution.action}",), incomplete=True
            )
        selected = resolution.profile.selected
        adapter = TextEmbeddingShardAdapter(
            model=request.model,
            inputs_path=request.inputs_path,
            cache_path=request.cache_path,
            work_dir=work_dir,
            remote_dir=work_dir,
            stage_runner=run_kaggle_stage,
            runtime_profile=selected,
            seconds_per_character=seconds_per_character(
                selected.to_dict(), resolution.profile.measurements
            ),
            force=request.force,
        )
        margin = shard_margin_seconds(request.budget_seconds)
        if request.dry_run:
            units = adapter.missing()
            shards = plan_shards(
                units,
                setup_seconds=adapter.setup_seconds(),
                budget_seconds=request.budget_seconds,
                margin_seconds=margin,
                slots=2 * len(contexts),
            )
            hours = (
                sum(unit.seconds for unit in units)
                + len(shards) * adapter.setup_seconds()
            ) / 3600
            return TextEmbeddingResult(
                None,
                (
                    f"missing_texts={len(units)}",
                    f"planned_shards={len(shards)}",
                    f"estimated_gpu_hours={hours:.1f}",
                ),
                incomplete=True,
            )
        report = run_shards(
            adapter,
            contexts,
            shared_registry(work_dir / "jobs.json", WORK_DIR),
            SchedulerSettings(
                parallel=request.parallel or 2 * len(contexts),
                budget_seconds=request.budget_seconds,
                margin_seconds=margin,
                max_sessions=None,
                drain=request.drain,
            ),
            log=lambda line: print(line, file=sys.stderr, flush=True),
        )
        left = len(adapter.missing())
        return TextEmbeddingResult(
            request.cache_path,
            (
                f"missing_texts={left}",
                f"sessions={report.shards_run}",
                f"stop={report.stop.value}",
            ),
            incomplete=bool(left),
            quota=report.quota_table,
        )


class OpenRouterEmbedder:
    """Embeds batches of texts with one OpenAI-compatible model and checks the answer."""

    def __init__(self, client: AsyncOpenAI, model: str, dimension: int) -> None:
        """Embed with `model` through `client`; every vector must have `dimension` values."""
        self._client = client
        self._model = model
        self._dimension = dimension

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """The vectors of `texts`, in order.

        Raises:
            TextEmbeddingError: the answer has too few vectors or a vector of the wrong size.
        """
        response = await self._client.embeddings.create(
            model=self._model, input=list(texts), encoding_format="float"
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        if len(ordered) != len(texts):
            raise TextEmbeddingError(
                f"{self._model} returned {len(ordered)} vectors for {len(texts)} texts"
            )
        for item in ordered:
            if len(item.embedding) != self._dimension:
                raise TextEmbeddingError(
                    f"{self._model} returned a {len(item.embedding)}-dimension vector, "
                    f"expected {self._dimension}"
                )
        return [list(item.embedding) for item in ordered]


def openrouter_api_key(env_file: Path = PROJECT_ENV_FILE) -> str:
    """The OpenRouter key from the process environment or the repository `.env`.

    Raises:
        TextEmbeddingError: no key is set.
    """
    key = os.environ.get(OPENROUTER_KEY_VARIABLE) or parse_env_file(env_file).get(
        OPENROUTER_KEY_VARIABLE
    )
    if not key:
        raise TextEmbeddingError(f"{OPENROUTER_KEY_VARIABLE} is not set in {env_file}")
    return key


class OpenRouterTextEmbeddingBackend:
    """Embeds the texts the cache lacks through OpenRouter, 32 per request, 4 at a time.

    Failed requests are retried by the openai SDK; vectors are cached batch by batch, so a
    run that stops resumes with only the texts still missing.
    """

    def __init__(self, client: AsyncOpenAI | None = None) -> None:
        """Use `client`, or build one from `OPENROUTER_API_KEY` when a run needs it."""
        self._client = client

    def run(self, request: TextEmbeddingRequest) -> TextEmbeddingResult:
        """Fill the cache of the request's model with the vectors it lacks."""
        if request.dimension is None:
            raise ValueError("an OpenRouter embedding needs --dimension")
        if request.dry_run:
            open_text_cache(request.cache_path, request.model, request.dimension)
            return TextEmbeddingResult(None, ("dry-run",))
        if request.force:
            request.cache_path.unlink(missing_ok=True)
        cache = open_text_cache(request.cache_path, request.model, request.dimension)
        missing = cache.missing(read_embedding_inputs(request.inputs_path))
        if not missing:
            return TextEmbeddingResult(request.cache_path, ("cached",))
        asyncio.run(self._embed(missing, cache, request))
        return TextEmbeddingResult(
            request.cache_path, (f"embedded={len(missing)}", "backend=openrouter")
        )

    async def _embed(
        self,
        missing: Sequence[EmbeddingInput],
        cache: TextEmbeddingCache,
        request: TextEmbeddingRequest,
    ) -> None:
        client = self._client or build_async_openai(
            api_key=openrouter_api_key(),
            base_url=OPENROUTER_BASE_URL,
            timeout=request.request_timeout_seconds,
            max_retries=OPENROUTER_MAX_RETRIES,
            traced=False,
        )
        embedder = OpenRouterEmbedder(client, request.model, cache.vector_dim)
        semaphore = asyncio.Semaphore(OPENROUTER_CONCURRENCY)

        async def embed_batch(
            batch: Sequence[EmbeddingInput],
        ) -> tuple[Sequence[EmbeddingInput], list[list[float]]]:
            async with semaphore:
                return batch, await embedder.embed(
                    [item.embedding_text for item in batch]
                )

        tasks = [
            asyncio.create_task(
                embed_batch(missing[start : start + OPENROUTER_BATCH_SIZE])
            )
            for start in range(0, len(missing), OPENROUTER_BATCH_SIZE)
        ]
        try:
            for finished in asyncio.as_completed(tasks):
                batch, vectors = await finished
                for item, vector in zip(batch, vectors, strict=True):
                    cache.set(item.embedding_text_sha256, vector)
        finally:
            for task in tasks:
                task.cancel()
            if self._client is None:
                await client.close()
