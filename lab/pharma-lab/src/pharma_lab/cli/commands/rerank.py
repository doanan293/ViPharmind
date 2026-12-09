from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, cast

import typer

from pharma_lab.cli.runtime import (
    CommandResult,
    CommandStatus,
    run_handler,
    state_from_context,
)
from pharma_lab.common.config.defaults import (
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
    DEFAULT_RERANKER_MODEL,
)
from pharma_lab.common.config.enums import Backend
from pharma_lab.common.config.paths import run_dir
from pharma_lab.retrieval.rerank.rerank_log import open_rerank_log
from pharma_lab.retrieval.rerank.rerank_service import (
    KaggleRerankBackend,
    LocalRerankBackend,
    RerankRequest,
    RerankStageResult,
)


def rerank(
    ctx: typer.Context,
    run: Annotated[str, typer.Option("--run")] = cast(str, ...),
    backend: Annotated[Backend, typer.Option("--backend")] = Backend.LOCAL,
    model: Annotated[str, typer.Option("--model")] = DEFAULT_RERANKER_MODEL,
    force: Annotated[bool, typer.Option("--force")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    budget_seconds: Annotated[
        int, typer.Option("--budget-seconds")
    ] = DEFAULT_BUDGET_SECONDS,
    request_timeout_seconds: Annotated[
        float, typer.Option("--request-timeout-seconds")
    ] = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    benchmark: Annotated[
        bool,
        typer.Option(
            "--benchmark",
            help="Measure local llama-reranker levels and store the lowest-p95 profile.",
        ),
    ] = False,
    kaggle_account: Annotated[
        str | None,
        typer.Option(
            "--kaggle-account",
            help=(
                "Kaggle account profile accN, a comma list (acc1,acc3), or 'auto' "
                "for every account: each shard goes to the one with the most quota."
            ),
        ),
    ] = None,
    max_runs: Annotated[
        int | None,
        typer.Option(
            "--max-runs",
            min=1,
            help="Stop after this many Kaggle sessions (default: until complete "
            "or out of quota).",
        ),
    ] = None,
    parallel: Annotated[
        int | None,
        typer.Option(
            "--parallel",
            min=1,
            help="Kaggle shards at once (default: two sessions per account).",
        ),
    ] = None,
    drain: Annotated[
        bool,
        typer.Option(
            "--drain",
            help="Kaggle: let running kernels finish, start no new one.",
        ),
    ] = False,
    recover_kernel: Annotated[
        str | None,
        typer.Option(
            "--recover-kernel",
            help="OWNER/KERNEL-SLUG of a finished Kaggle kernel whose scores are "
            "merged into the local score cache (kaggle backend).",
        ),
    ] = None,
) -> None:
    if backend is Backend.LOCAL:
        adapter: LocalRerankBackend | KaggleRerankBackend = LocalRerankBackend()
    elif backend is Backend.KAGGLE:
        adapter = KaggleRerankBackend()
    else:
        raise typer.BadParameter(
            f"rerank supports --backend local or kaggle, not {backend.value}",
            param_hint="--backend",
        )
    request = RerankRequest(
        run_root=run_dir(run),
        model=model,
        force=force,
        dry_run=dry_run,
        budget_seconds=budget_seconds,
        request_timeout_seconds=request_timeout_seconds,
        benchmark=benchmark,
        kaggle_account=kaggle_account,
        max_runs=max_runs,
        recover_kernel=recover_kernel,
        parallel=parallel,
        drain=drain,
    )
    run_handler(state_from_context(ctx), lambda: _logged(backend, request, adapter.run))


def _logged(
    backend: Backend,
    request: RerankRequest,
    run: Callable[[RerankRequest], RerankStageResult],
) -> CommandResult:
    log = open_rerank_log(request.model, echo=False)
    log(
        f"command backend={backend.value} run={request.run_root.name} "
        f"model={request.model} kaggle_account={request.kaggle_account or 'default'} "
        f"max_runs={request.max_runs or 'unlimited'} force={request.force} "
        f"dry_run={request.dry_run} benchmark={request.benchmark}"
    )
    try:
        result = run(request)
    except BaseException as error:
        log(f"command error={type(error).__name__}: {error}")
        raise
    status = "incomplete" if result.incomplete else "complete"
    log(f"command status={status} actions={' | '.join(result.actions)}")
    return _result(result)


def _result(result: RerankStageResult) -> CommandResult:
    return CommandResult(
        "rerank",
        CommandStatus.INCOMPLETE if result.incomplete else CommandStatus.COMPLETE,
        result.artifact_dir,
        {
            "actions": result.actions,
            "subset_sha256": result.subset_sha256,
            "variant_sha256": result.variant_sha256,
            "benchmark_report": result.benchmark_report,
            "benchmark_levels": result.benchmark_levels,
            "quota": result.quota,
        },
    )
