"""The corpus-embedding step on Kaggle: shards for the scheduler and the backend that runs them.

The unit of work is one text, named by its digest. What is missing is read from the local
text cache (the source of truth); a shard is a file of the texts it embeds, so the same
texts always give the same job and a relaunched command attaches to the running kernel.
Every artifact, partial ones included, is merged into the cache as it arrives.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from pharma_lab.common.cache.jsonl_records import merge_records
from pharma_lab.common.config.paths import GGUF_ROOT, WORK_DIR
from pharma_lab.kaggle.job_lock import kaggle_cache_lock, kaggle_job_lock
from pharma_lab.kaggle.job_registry import ShardRecord
from pharma_lab.kaggle.models import (
    CloudArtifact,
    PipelineResult,
    StageJob,
    StageName,
)
from pharma_lab.kaggle.sessions import ReservedAccount
from pharma_lab.kaggle.shards import Shard, WorkUnit
from pharma_lab.models.embedding.service import (
    TextEmbeddingRequest,
    TextEmbeddingResult,
    open_text_cache,
)
from pharma_lab.models.embedding.text_embeddings import (
    EmbeddingInput,
    cache_record_key,
    read_embedding_inputs,
    write_embedding_inputs,
)
from pharma_lab.models.embedding.timing import SECONDS_PER_TEXT, seconds_per_character
from pharma_lab.models.runtime.catalog import require_model
from pharma_lab.models.runtime.runtime_profiles import RuntimeCandidate

# Starting an embedding kernel: boot, runtime dataset, model load.
SETUP_SECONDS = 300.0

StageRunner = Callable[..., PipelineResult]


class TextEmbeddingShardAdapter:
    stage = "corpus-embed"

    def __init__(
        self,
        *,
        model: str,
        inputs_path: Path,
        cache_path: Path,
        work_dir: Path,
        remote_dir: Path,
        stage_runner: StageRunner,
        runtime_profile: RuntimeCandidate,
        seconds_per_character: float,
        force: bool = False,
    ) -> None:
        self.model = model
        self._inputs_path = inputs_path
        self._cache_path = cache_path
        self._work_dir = work_dir
        self._remote_dir = remote_dir
        self._stage_runner = stage_runner
        self._profile = runtime_profile
        self._seconds_per_character = seconds_per_character
        self._force = force
        self._attach: set[str] = set()
        self._inputs: dict[str, EmbeddingInput] | None = None
        # Digests the cache holds, read once: loading a cache of 2,560-dimension vectors
        # takes seconds, and only this command adds to it. With --force the cache's
        # vectors do not count; a text is done once this command has merged it.
        self._done: set[str] | None = None

    def _all(self) -> dict[str, EmbeddingInput]:
        if self._inputs is None:
            self._inputs = {
                item.embedding_text_sha256: item
                for item in read_embedding_inputs(self._inputs_path)
            }
        return self._inputs

    def _finished(self) -> set[str]:
        if self._done is None:
            self._done = (
                set()
                if self._force
                else set(open_text_cache(self._cache_path, self.model).digests())
            )
        return self._done

    def missing(self) -> Sequence[WorkUnit]:
        finished = self._finished()
        return [
            WorkUnit(
                digest,
                SECONDS_PER_TEXT
                + len(item.embedding_text) * self._seconds_per_character,
            )
            for digest, item in sorted(self._all().items())
            if digest not in finished
        ]

    def setup_seconds(self) -> float:
        return SETUP_SECONDS

    def preferred_profile(self, shard: Shard, record: ShardRecord | None) -> str | None:
        if record is None:
            return None
        self._attach.add(shard.shard_id)
        return record.profile

    def run_shard(self, shard: Shard, reserved: ReservedAccount) -> PipelineResult:
        inputs = self._all()
        path = self._work_dir / f"missing_inputs.shard-{shard.shard_id}.jsonl"
        write_embedding_inputs((inputs[unit.key] for unit in shard.units), path)

        def sink(_job: StageJob, artifact: CloudArtifact) -> None:
            self._merge(artifact.data_path)

        return self._stage_runner(
            stage=StageName.CORPUS_EMBED,
            model=self.model,
            input_path=path,
            output_dir=self._remote_dir,
            gguf_root=GGUF_ROOT,
            force=False,
            check_only=False,
            max_runs=1,
            budget_seconds=reserved.budget_seconds,
            runtime_profile=self._profile,
            kaggle_account=reserved.profile,
            # After --force the account's old vectors are what is being replaced.
            resume_remote=(not self._force) or shard.shard_id in self._attach,
            artifact_sink=sink,
        )

    def merge(self, shard: Shard, result: PipelineResult) -> int:
        if result.artifact_path is not None:
            self._merge(result.artifact_path)
        finished = self._finished()
        return sum(1 for unit in shard.units if unit.key in finished)

    def _merge(self, artifact_path: Path) -> None:
        remote = open_text_cache(artifact_path, self.model)
        digests = remote.digests()
        with kaggle_cache_lock(self._cache_path):
            merge_records(
                self._cache_path,
                remote.records_for(digests),
                key=cache_record_key,
                equivalent=lambda left, right: left["embedding"] == right["embedding"],
            )
        self._finished().update(digests)


class KaggleTextEmbeddingBackend:
    def run(self, request: TextEmbeddingRequest) -> TextEmbeddingResult:
        with kaggle_job_lock(request.cache_path):
            return self._run_unlocked(request)

    @staticmethod
    def _run_unlocked(request: TextEmbeddingRequest) -> TextEmbeddingResult:
        from pharma_lab.kaggle.auto_profile import (
            ensure_runtime_profile,
        )
        from pharma_lab.kaggle.job_registry import shared_registry
        from pharma_lab.kaggle.models import StageName
        from pharma_lab.kaggle.scheduler import (
            SchedulerSettings,
            run_shards,
            shard_margin_seconds,
        )
        from pharma_lab.kaggle.service import (
            resolve_session_contexts,
            run_kaggle_stage,
        )
        from pharma_lab.kaggle.shards import plan_shards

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
