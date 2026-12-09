"""Resumable, concurrent E2E run over the golden set (spec §6.3)."""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from pharma_lab.agents.wiring import agent_deps, decision_roles
from pharma_lab.bundle.contract import KnowledgeBundle
from pharma_lab.bundle.files import read_bundle
from pharma_lab.common.artifacts.manifest import sha256_file, write_json
from pharma_lab.common.identity import release_id_for_bundle
from pharma_lab.common.settings import LabSettings
from pharma_lab.e2e.golden.golden import Category, GoldenItem, load_golden
from pharma_lab.e2e.golden.golden_changes import SUPERSEDED, reconcile_golden
from pharma_lab.e2e.runs.configs import (
    E2EConfig,
    config_label,
    graph_for,
    parse_pipeline_options,
    pipeline_for,
    pipeline_record,
    settings_for,
    uses_retrieval,
)
from pharma_lab.e2e.runs.executor import BackendTurnExecutor, ClosedBookExecutor
from pharma_lab.e2e.runs.records import (
    ANSWERS_FILE,
    AnswerRecord,
    DecisionRecord,
    JsonlStore,
)
from pharma_lab.e2e.runs.run_identity import (
    RUN_FILE,
    git_commit,
    identity_from_settings,
    open_run,
)
from pharma_lab.models.llm.openai_adapter import OpenAiLlmAdapter
from pharma_lab.models.llm.systemone import SystemOneAdapter
from pharma_lab.retrieval.engine.bundle_reader import bundle_digest
from pharma_lab.retrieval.engine.models import Query, QueryOrigin
from pharma_lab.retrieval.engine.service import RetrievalService
from pharma_lab.retrieval.engine.stack import build_engine

NO_RELEASE = "none"


def bundle_release_id(bundle: KnowledgeBundle) -> uuid.UUID:
    """The release a run answers from: the one the bundle's digest names."""
    return release_id_for_bundle(bundle_digest(bundle))


async def check_bundle_indexed(
    service: RetrievalService, probe_query: str, release_id: uuid.UUID
) -> None:
    """Refuse a run whose Qdrant collection holds no points of the bundle's release.

    Without them every turn would search nothing and score as an abstention.
    """
    result = await service.search(
        [Query(text=probe_query, origin=QueryOrigin.INITIAL)], rerank_query=probe_query
    )
    if result.error is not None:
        raise RuntimeError(f"retrieval failed: {result.error}")
    releases = {hit.release_id for hit in result.items}
    if releases != {release_id}:
        raise RuntimeError(
            f"expected hits from the bundle's release {release_id}, found "
            f"{sorted(map(str, releases))}; load the bundle into Qdrant with load_index"
        )


class TurnExecutor(Protocol):
    async def execute(self, item: GoldenItem) -> AnswerRecord: ...


@dataclass(frozen=True)
class RunSummary:
    total: int
    ran: int
    errors: int


class DecisionVersionGuard:
    """Keeps the decision model's version in run.json and refuses a different one.

    The hosted model alias moves; answers from two versions must not share a run."""

    def __init__(self, directory: Path) -> None:
        self._path = Path(directory) / RUN_FILE

    def _stored(self) -> dict[str, object]:
        if not self._path.is_file():
            return {}
        return json.loads(self._path.read_text(encoding="utf-8"))

    def observe(self, decisions: Sequence[DecisionRecord]) -> None:
        for decision in decisions:
            stored = self._stored()
            known = stored.get("decision_model_version")
            if known is None:
                write_json(
                    self._path, {**stored, "decision_model_version": decision.model}
                )
            elif known != decision.model:
                raise ValueError(
                    f"decision model version changed from {known} to {decision.model}; "
                    "start a new --run"
                )


async def run_items(
    items: Sequence[GoldenItem],
    executor: TurnExecutor,
    store: JsonlStore[AnswerRecord],
    *,
    config: str,
    concurrency: int,
    retry_errors: bool,
    decision_guard: DecisionVersionGuard | None = None,
    stop_at: float | None = None,
    clock: Callable[[], float] = time.time,
    session: str | None = None,
) -> RunSummary:
    """Answer every item without a final record; errors rerun only on request.

    Answers superseded by a revised golden item always run again. From `stop_at` (a
    `clock()` reading) no new item starts; the ones already running finish and the rest
    stay unanswered, so a session with a deadline ends on its own.
    """
    if concurrency < 1:
        raise ValueError("--concurrency must be >= 1")
    latest = store.latest()
    pending = [
        item
        for item in items
        if item.item_id not in latest
        or latest[item.item_id].status == SUPERSEDED
        or (retry_errors and latest[item.item_id].retryable)
    ]
    semaphore = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()
    stopped: list[ValueError] = []
    started = 0

    async def answer(item: GoldenItem) -> None:
        nonlocal started
        async with semaphore:
            if stopped or (stop_at is not None and clock() >= stop_at):
                return
            started += 1
            try:
                record = await executor.execute(item)
            except Exception as error:  # a failed item must not stop the run
                record = AnswerRecord.failed(item.item_id, config, error, session)
        async with lock:
            if decision_guard is not None:
                try:
                    decision_guard.observe(record.decisions)
                except ValueError as error:
                    stopped.append(error)
                    return
            store.append(record)

    await asyncio.gather(*(answer(item) for item in pending))
    if stopped:
        raise stopped[0]
    final = store.latest()
    errors = sum(
        1 for item in items if item.item_id in final and final[item.item_id].retryable
    )
    return RunSummary(total=len(items), ran=started, errors=errors)


def spread(items: Sequence[GoldenItem], limit: int | None) -> list[GoldenItem]:
    """`limit` items taken evenly across the (id-sorted) golden set."""
    if limit is None or limit >= len(items):
        return list(items)
    if limit < 1:
        raise ValueError("--limit must be >= 1")
    step = math.ceil(len(items) / limit)
    return list(items[::step])[:limit]


def select_items(
    items: Sequence[GoldenItem], *, limit: int | None, category: Category | None
) -> list[GoldenItem]:
    """The items of one category (all when None), then `limit` of them spread evenly."""
    chosen = [item for item in items if category is None or item.category is category]
    return spread(chosen, limit)


@dataclass(frozen=True)
class E2ERunRequest:
    run_root: Path
    config: E2EConfig
    golden_path: Path
    env_file: Path
    # The knowledge bundle the chunk text and the release id come from.
    bundle: Path
    concurrency: int = 8
    retry_errors: bool = False
    limit: int | None = None
    category: Category | None = None
    # Evaluation may wait longer than the production turn deadline; recorded in run.json.
    deadline_seconds: float | None = None
    # key=value overrides of the configuration's PipelineOptions (--pipeline-option).
    pipeline_options: tuple[str, ...] = ()
    # The commit of a run made outside the checkout (a Kaggle kernel has no git).
    commit: str | None = None
    # Only these golden items (a shard); limit and category then do not apply.
    only_ids: frozenset[str] | None = None
    # No new item starts after this `time.time()` reading (the session deadline).
    stop_at: float | None = None
    # Names the kernel session in the failures it records (kernel runs).
    session: str | None = None
    # Versions of what produced the answers, recorded in run.json (kernel runs).
    software: Mapping[str, object] = field(default_factory=dict)


def requested_items(
    golden: Sequence[GoldenItem],
    *,
    only_ids: frozenset[str] | None,
    limit: int | None,
    category: Category | None,
) -> list[GoldenItem]:
    """The items of a run: a shard's own ids, or the category and limit selection."""
    if only_ids is None:
        return select_items(golden, limit=limit, category=category)
    unknown = sorted(only_ids - {item.item_id for item in golden})
    if unknown:
        raise ValueError(f"not golden items: {', '.join(unknown)}")
    return [item for item in golden if item.item_id in only_ids]


def run_extra(concurrency: int, software: Mapping[str, object]) -> dict[str, object]:
    """What run.json records besides the identity; `software` only when given, so runs
    made before it existed keep the same file."""
    extra: dict[str, object] = {"concurrency": concurrency}
    if software:
        extra["software"] = dict(software)
    return extra


def with_deadline(settings: LabSettings, seconds: float | None) -> LabSettings:
    if seconds is None:
        return settings
    if seconds <= 0:
        raise ValueError("--deadline-seconds must be positive")
    agent = settings.agent
    budget = agent.budget.model_copy(update={"deadline_seconds": seconds})
    return settings.model_copy(
        update={"agent": agent.model_copy(update={"budget": budget})}
    )


def release_probe(golden: Sequence[GoldenItem]) -> str:
    """A question that reads the corpus, taken from the whole golden set so that a run
    of one category without answerable items can still name its release."""
    return next(
        item.question for item in golden if item.category is Category.ANSWERABLE
    )


def config_dir(run_root: Path, config: E2EConfig | str) -> Path:
    return Path(run_root) / str(config)


def run_e2e(request: E2ERunRequest) -> RunSummary:
    golden = load_golden(request.golden_path)
    items = requested_items(
        golden,
        only_ids=request.only_ids,
        limit=request.limit,
        category=request.category,
    )
    settings = settings_for(LabSettings(_env_file=request.env_file), request.config)
    settings = with_deadline(settings, request.deadline_seconds)
    pipeline = parse_pipeline_options(
        pipeline_for(request.config), request.pipeline_options
    )
    label = config_label(request.config, request.pipeline_options)
    directory = config_dir(request.run_root, label)
    reconcile_golden(directory, request.golden_path, golden)
    # The closed-book baseline reads no corpus, so it has no release.
    bundle = read_bundle(request.bundle) if uses_retrieval(request.config) else None
    release_id = NO_RELEASE if bundle is None else str(bundle_release_id(bundle))
    store = JsonlStore(directory / ANSWERS_FILE, AnswerRecord)
    llm = OpenAiLlmAdapter(settings.llm)

    def open_directory() -> None:
        open_run(
            directory,
            identity_from_settings(
                settings,
                golden_sha256=sha256_file(request.golden_path),
                config=label,
                pipeline=pipeline_record(pipeline),
                release_id=release_id,
            ),
            commit=request.commit or git_commit(Path(__file__).resolve().parent),
            extra=run_extra(request.concurrency, request.software),
        )

    def answer_all(executor: TurnExecutor) -> RunSummary:
        return runner.run(
            run_items(
                items,
                executor,
                store,
                config=label,
                concurrency=request.concurrency,
                retry_errors=request.retry_errors,
                decision_guard=DecisionVersionGuard(directory),
                stop_at=request.stop_at,
                session=request.session,
            )
        )

    with asyncio.Runner() as runner:
        if bundle is None:
            open_directory()
            return answer_all(ClosedBookExecutor(llm=llm, config=label))
        engine = build_engine(settings, bundle)
        decision = SystemOneAdapter(settings.llm) if decision_roles(settings) else None
        try:
            runner.run(
                check_bundle_indexed(
                    engine.service, release_probe(golden), uuid.UUID(release_id)
                )
            )
            open_directory()
            deps = agent_deps(
                settings, retrieval=engine.service, llm=llm, decision=decision
            )
            return answer_all(
                BackendTurnExecutor(
                    graph=graph_for(request.config),
                    llm=deps.llm,
                    retrieval=deps.retrieval,
                    limits=settings.agent.budget,
                    pipeline=pipeline,
                    config=label,
                    decisions=deps.decisions,
                    guard_thresholds=deps.guardrail.thresholds,
                    agent_model=deps.agent_model,
                )
            )
        finally:
            runner.run(engine.aclose())
            if decision is not None:
                runner.run(decision.aclose())
