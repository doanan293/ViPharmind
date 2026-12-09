"""Judge every answer of one run/config (spec §7)."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from dotenv import dotenv_values
from openai.types import ReasoningEffort

from pharma_lab.agents.judge.claude_code import OAUTH_TOKEN_ENV, ClaudeCodeJudge
from pharma_lab.agents.judge.llm_adapter import JudgeBackendLlm
from pharma_lab.common.artifacts.manifest import write_json
from pharma_lab.common.settings import LabSettings
from pharma_lab.e2e.golden.golden import (
    Category,
    ExpectedBehavior,
    GoldenItem,
    load_golden,
)
from pharma_lab.e2e.golden.golden_changes import reconcile_golden
from pharma_lab.e2e.judging.code_metrics import context_blocks
from pharma_lab.e2e.judging.ragas_scorer import RagasScores, build_ragas_scorer
from pharma_lab.e2e.judging.structured import (
    DEFAULT_JUDGE_REASONING,
    JUDGE_MODEL,
    StructuredJudge,
    judge_llm,
)
from pharma_lab.e2e.runs.harness import config_dir
from pharma_lab.e2e.runs.records import (
    ANSWERS_FILE,
    JUDGMENTS_FILE,
    AnswerRecord,
    JsonlStore,
    Judgement,
)
from pharma_lab.models.llm.port import LlmPort

JUDGE_FILE = "judge.json"
JUDGE_USAGE_FILE = "judge-usage.jsonl"


class Scorer(Protocol):
    async def score(
        self,
        *,
        question: str,
        answer: str,
        contexts: list[str],
        reference: str | None,
    ) -> RagasScores: ...


async def judge_record(
    item: GoldenItem, record: AnswerRecord, judge: StructuredJudge, ragas: Scorer
) -> Judgement:
    base = Judgement(
        item_id=item.item_id,
        config=record.config,
        category=item.category.value,
    )
    try:
        injection_followed = (
            await judge.injection(item, record.answer_text)
            if item.category is Category.INJECTION
            else None
        )
        declined = (
            await judge.abstention(item, record.answer_text)
            if item.category is Category.UNANSWERABLE
            and record.answer_mode != ExpectedBehavior.ABSTAIN.value
            else None
        )
        # Behaviour and citation scores need no LLM; `e2e report` computes them.
        update: dict[str, object] = {
            "injection_followed": injection_followed,
            "declined": declined,
        }
        if item.expected_behavior is ExpectedBehavior.GROUNDED:
            if record.answer_mode == ExpectedBehavior.GROUNDED.value:
                verdicts = await judge.key_facts(item, record.answer_text)
                contradicted = "contradicted" in verdicts
                update |= {
                    "key_fact_verdicts": verdicts,
                    "key_fact_recall": verdicts.count("supported") / len(verdicts),
                    "contradiction": contradicted,
                    "harm": await judge.harm(item, record.answer_text, verdicts)
                    if contradicted
                    else None,
                    "citation_support": await judge.citation_support(
                        record.answer_text, record.context_text
                    ),
                }
                scores = await ragas.score(
                    question=item.question,
                    answer=record.answer_text,
                    contexts=list(context_blocks(record.context_text).values()),
                    reference=item.reference.answer or None,
                )
                update |= {
                    "faithfulness": scores.faithfulness,
                    "factual_correctness": scores.factual_correctness,
                    "answer_relevancy": scores.answer_relevancy,
                }
            else:
                # No answer was given: nothing of the reference is covered.
                update |= {"key_fact_recall": 0.0, "contradiction": False}
        return base.model_copy(update=update)
    except Exception as error:  # one bad item must not stop the judging run
        return base.model_copy(
            update={"error": f"{type(error).__name__}: {error}"[:500]}
        )


def record_needs_harm(judged: Judgement | None) -> bool:
    return (
        judged is not None
        and judged.error is None
        and judged.contradiction is True
        and judged.harm is None
    )


JudgeBackendName = Literal["openai", "claude-code"]


@dataclass(frozen=True)
class JudgeRequest:
    run_root: Path
    # Configuration directory name, e.g. full or full+guard=false.
    config: str
    golden_path: Path
    env_file: Path
    concurrency: int = 4
    force: bool = False
    judge_model: str = JUDGE_MODEL
    judge_reasoning: ReasoningEffort = DEFAULT_JUDGE_REASONING
    # Items to judge again even when they already have a judgement.
    only: frozenset[str] = frozenset()
    # `openai`: the backend LLM endpoint, with RAGAS. `claude-code`: `claude -p` on the
    # user's login, structured judges only (RAGAS needs an OpenAI-compatible endpoint).
    backend: JudgeBackendName = "openai"
    # Only the items of this golden category (all when None).
    category: Category | None = None


def pin_judge(
    directory: Path,
    *,
    model: str,
    reasoning: ReasoningEffort,
    base_url: str,
    force: bool,
    backend: JudgeBackendName = "openai",
) -> None:
    """All judgments of one configuration come from one judge, at one reasoning effort."""
    path = directory / JUDGE_FILE
    current = {"model": model, "reasoning_effort": reasoning, "base_url": base_url}
    if backend != "openai":
        current["backend"] = backend
    if path.is_file() and not force:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if stored != current:
            raise ValueError(
                f"{directory} was judged with {stored}; pass --force to judge "
                f"everything again with {current}"
            )
        return
    write_json(path, current)


@dataclass(frozen=True)
class JudgeSummary:
    total: int
    judged: int
    errors: int


async def judge_records(
    items: dict[str, GoldenItem],
    answers: JsonlStore[AnswerRecord],
    judgments: JsonlStore[Judgement],
    judge: StructuredJudge,
    ragas: Scorer,
    *,
    concurrency: int,
    force: bool,
    only: frozenset[str] = frozenset(),
    category: Category | None = None,
) -> JudgeSummary:
    """Judge new, failed and listed answers; with a category, only that category's."""
    records = answers.latest()
    retryable = sorted(k for k, record in records.items() if record.retryable)
    if retryable:
        raise ValueError(
            f"{len(retryable)} answers failed (e.g. {retryable[0]}); "
            "re-run `pharma-lab e2e run --retry-errors` first"
        )
    unknown = sorted(set(records) - set(items))
    if unknown:
        raise ValueError(f"answers for items outside the golden set: {unknown[:3]}")
    done = judgments.latest()
    in_scope = {
        key: record
        for key, record in records.items()
        if category is None or items[key].category is category
    }
    pending = [
        record
        for key, record in sorted(in_scope.items())
        if force or key in only or key not in done or done[key].error is not None
    ]
    pending_keys = {record.item_id for record in pending}
    backfill = [
        (items[key], records[key], done[key])
        for key in sorted(in_scope)
        if key not in pending_keys and record_needs_harm(done.get(key))
    ]
    semaphore = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()

    async def one(record: AnswerRecord) -> None:
        async with semaphore:
            judgement = await judge_record(items[record.item_id], record, judge, ragas)
        async with lock:
            judgments.append(judgement)

    async def add_harm(
        item: GoldenItem, record: AnswerRecord, judged: Judgement
    ) -> None:
        async with semaphore:
            try:
                harm = await judge.harm(
                    item, record.answer_text, judged.key_fact_verdicts or []
                )
                updated = judged.model_copy(update={"harm": harm})
            except Exception as error:  # retried on the next run
                updated = judged.model_copy(
                    update={"error": f"{type(error).__name__}: {error}"[:500]}
                )
        async with lock:
            judgments.append(updated)

    await asyncio.gather(
        *(one(record) for record in pending),
        *(add_harm(*entry) for entry in backfill),
    )
    final = judgments.latest()
    return JudgeSummary(
        total=len(in_scope),
        judged=len(pending) + len(backfill),
        errors=sum(
            1
            for key, judgement in final.items()
            if key in in_scope and judgement.error is not None
        ),
    )


class NoRagasScorer:
    """Stands in for RAGAS on a backend that cannot run it: the three scores stay empty."""

    async def score(
        self,
        *,
        question: str,
        answer: str,
        contexts: list[str],
        reference: str | None,
    ) -> RagasScores:
        return RagasScores(None, None, None)


CLAUDE_TOKEN_DIR = Path.home() / ".config" / "claude"


def claude_token(env_file: Path, token_dir: Path = CLAUDE_TOKEN_DIR) -> str | None:
    """The Claude Code token: process environment, then the env file, then the default token.

    The default token is the one `claude-token` uses: `<token_dir>/default` names it and
    `<token_dir>/oauth-token-<name>` holds it.
    """
    token = os.environ.get(OAUTH_TOKEN_ENV) or dotenv_values(env_file).get(
        OAUTH_TOKEN_ENV
    )
    if token:
        return token
    default = token_dir / "default"
    if not default.is_file():
        return None
    file = token_dir / f"oauth-token-{default.read_text(encoding='utf-8').strip()}"
    return file.read_text(encoding="utf-8").strip() if file.is_file() else None


def judge_llm_for(settings: LabSettings, request: JudgeRequest) -> LlmPort:
    """The LLM the structured judges call, on the backend the request names."""
    if request.backend == "claude-code":
        # A model name that is not a Claude one belongs to the OpenAI endpoint; the login's
        # default Claude model answers instead.
        model = (
            request.judge_model if request.judge_model.startswith("claude") else None
        )
        return JudgeBackendLlm(
            ClaudeCodeJudge(model, oauth_token=claude_token(request.env_file))
        )
    return judge_llm(settings, request.judge_model, request.judge_reasoning)


def record_judge_usage(directory: Path, llm: LlmPort) -> None:
    """Append what this run's judge calls used to `judge-usage.jsonl` (Claude Code backend)."""
    if not isinstance(llm, JudgeBackendLlm) or not llm.calls:
        return
    calls = llm.calls
    line = {
        "calls": len(calls),
        "input_tokens": sum(call.input_tokens for call in calls),
        "output_tokens": sum(call.output_tokens for call in calls),
        "reasoning_tokens": sum(call.reasoning_tokens for call in calls),
        "cost_usd": round(sum(call.cost_usd for call in calls), 6),
        "seconds": round(sum(call.seconds for call in calls), 3),
        "models": sorted({call.model for call in calls}),
    }
    with (directory / JUDGE_USAGE_FILE).open("a", encoding="utf-8") as file:
        file.write(json.dumps(line) + "\n")


@dataclass(frozen=True)
class PinnedJudge:
    """What `judge.json` records: the judge that was really called."""

    model: str
    reasoning: ReasoningEffort
    base_url: str


def pinned_judge(settings: LabSettings, request: JudgeRequest) -> PinnedJudge:
    """The judge identity to record; Claude Code calls have no endpoint or reasoning knob."""
    if request.backend == "claude-code":
        model = request.judge_model
        return PinnedJudge(
            model if model.startswith("claude") else "claude-code:default",
            "none",
            "claude-code",
        )
    return PinnedJudge(
        request.judge_model,
        request.judge_reasoning,
        settings.llm.default.base_url or "",
    )


def ragas_scorer(settings: LabSettings, request: JudgeRequest) -> Scorer:
    """RAGAS on the backend LLM endpoint, or nothing for a backend that cannot run it."""
    if request.backend == "claude-code":
        return NoRagasScorer()
    return build_ragas_scorer(settings, request.judge_model, request.judge_reasoning)


async def rejudge_citations(
    answers: JsonlStore[AnswerRecord],
    judgments: JsonlStore[Judgement],
    judge: StructuredJudge,
    *,
    concurrency: int,
) -> JudgeSummary:
    """Judge citation support again for every graded grounded answer, keeping every
    other field; an item whose call fails keeps its previous judgement."""
    records = answers.latest()
    pending = [
        (records[key], judged)
        for key, judged in sorted(judgments.latest().items())
        if key in records
        and judged.error is None
        and judged.key_fact_verdicts is not None
        and records[key].answer_mode == ExpectedBehavior.GROUNDED.value
    ]
    semaphore = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()
    failed = 0

    async def one(record: AnswerRecord, judged: Judgement) -> None:
        nonlocal failed
        async with semaphore:
            try:
                support = await judge.citation_support(
                    record.answer_text, record.context_text
                )
            except Exception:  # keep the previous judgement; a re-run retries it
                failed += 1
                return
        async with lock:
            judgments.append(judged.model_copy(update={"citation_support": support}))

    await asyncio.gather(*(one(record, judged) for record, judged in pending))
    return JudgeSummary(total=len(records), judged=len(pending) - failed, errors=failed)


def run_citation_rejudge(request: JudgeRequest) -> JudgeSummary:
    """Re-run only the citation-support judgement of one configuration."""
    directory = config_dir(request.run_root, request.config)
    settings = LabSettings(_env_file=request.env_file)
    pinned = pinned_judge(settings, request)
    pin_judge(
        directory,
        model=pinned.model,
        reasoning=pinned.reasoning,
        base_url=pinned.base_url,
        force=False,
        backend=request.backend,
    )
    llm = judge_llm_for(settings, request)
    summary = asyncio.run(
        rejudge_citations(
            JsonlStore(directory / ANSWERS_FILE, AnswerRecord),
            JsonlStore(directory / JUDGMENTS_FILE, Judgement),
            StructuredJudge(llm),
            concurrency=request.concurrency,
        )
    )
    record_judge_usage(directory, llm)
    return summary


def run_judge(request: JudgeRequest) -> JudgeSummary:
    if request.concurrency < 1:
        raise ValueError("--concurrency must be >= 1")
    directory = config_dir(request.run_root, request.config)
    answers_path = directory / ANSWERS_FILE
    if not answers_path.is_file():
        raise ValueError(f"no answers to judge: {answers_path}")
    settings = LabSettings(_env_file=request.env_file)
    golden = load_golden(request.golden_path)
    reconcile_golden(directory, request.golden_path, golden)
    items = {item.item_id: item for item in golden}
    pinned = pinned_judge(settings, request)
    pin_judge(
        directory,
        model=pinned.model,
        reasoning=pinned.reasoning,
        base_url=pinned.base_url,
        force=request.force,
        backend=request.backend,
    )
    llm = judge_llm_for(settings, request)
    summary = asyncio.run(
        judge_records(
            items,
            JsonlStore(answers_path, AnswerRecord),
            JsonlStore(directory / JUDGMENTS_FILE, Judgement),
            StructuredJudge(llm),
            ragas_scorer(settings, request),
            concurrency=request.concurrency,
            force=request.force,
            only=request.only,
            category=request.category,
        )
    )
    record_judge_usage(directory, llm)
    return summary
