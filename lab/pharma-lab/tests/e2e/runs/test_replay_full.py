"""Replay a recorded `full` run through the lab's routing agent (spec §5.4).

Each answer record scripts the model: the guard passes or refuses as it did, rephrase
returns the recorded standalone query, the judge the recorded outcomes, refine the
recorded next queries and the answer the recorded text; each search round returns as
many chunks as were recorded. The lab agent must then take the same actions, send the
same search queries and make the same model calls per role (counted by RecordingLlm).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

from pharma_lab.agents.core.guardrail.models import LlmGuardVerdict
from pharma_lab.agents.core.schemas import (
    Audience,
    Intent,
    JudgeDecision,
    JudgeOutcome,
    Language,
    RefineResult,
    RephraseResult,
)
from pharma_lab.agents.routing.context import PipelineOptions
from pharma_lab.agents.routing.graph import build_chat_graph
from pharma_lab.common.config.paths import GOLDEN_E2E_PATH, e2e_run_dir
from pharma_lab.common.settings import BudgetLimits
from pharma_lab.e2e.golden.golden import GoldenItem, load_golden
from pharma_lab.e2e.runs.executor import BackendTurnExecutor
from pharma_lab.e2e.runs.records import ANSWERS_FILE, AnswerRecord, JsonlStore
from pharma_lab.e2e.runs.run_identity import RUN_FILE
from pharma_lab.models.llm.models import ChatMessage, LlmRole, LlmUsage, StreamDelta
from pharma_lab.retrieval.engine.models import Hit, Query, ReleaseScope
from pharma_lab.retrieval.engine.rerankers import NoopReranker
from pharma_lab.retrieval.engine.service import RetrievalConfig, RetrievalService

pytestmark = pytest.mark.integration

RUN_DIR = e2e_run_dir("e2e-gemini") / "full"
ITEMS = 20
NAMESPACE = uuid.UUID("5b0f8a52-3c1e-4d6f-9a7b-2e8c1d4f6a3b")
T = TypeVar("T", bound=BaseModel)


class ReplayLlm:
    """The model's side of one recorded turn."""

    def __init__(self, record: AnswerRecord) -> None:
        guard = record.steps[0].outcome
        self._answers: dict[LlmRole, list[BaseModel]] = {
            LlmRole.GUARDRAIL: [
                LlmGuardVerdict(
                    is_attack=guard == "blocked",
                    in_scope=guard != "out_of_scope",
                    reason="replay",
                )
            ],
            LlmRole.REPHRASE: [
                RephraseResult(
                    standalone_query=record.standalone_query or "",
                    audience=Audience.UNKNOWN,
                    language=Language.VI,
                    # A turn answered without a search was small talk to rephrase.
                    intent=Intent.PHARMA_QUESTION
                    if record.search_queries
                    else Intent.SMALLTALK,
                    subjects=[],
                )
            ],
            LlmRole.JUDGE: [
                JudgeDecision(
                    decision=JudgeOutcome(outcome),
                    gaps=[] if outcome == JudgeOutcome.ANSWER else ["gap"],
                    reason="replay",
                    confidence=1.0,
                )
                for outcome in record.judge_outcomes
            ],
            LlmRole.REFINE: [
                RefineResult(queries=queries) for queries in record.search_queries[1:]
            ],
        }
        self._text = record.answer_text

    async def structured(
        self, role: LlmRole, messages: Sequence[ChatMessage], schema: type[T]
    ) -> tuple[T, LlmUsage]:
        answer = self._answers[role].pop(0)
        assert isinstance(answer, schema)
        return answer, LlmUsage(prompt_tokens=1, completion_tokens=1)

    async def stream(
        self, role: LlmRole, messages: Sequence[ChatMessage]
    ) -> AsyncIterator[StreamDelta]:
        yield StreamDelta(text=self._text)
        yield StreamDelta(usage=LlmUsage(prompt_tokens=1, completion_tokens=1))


class ReplayRetriever:
    """Returns the recorded number of chunks for each search round."""

    def __init__(self, record: AnswerRecord) -> None:
        self._rounds = [
            [
                hit(f"{record.item_id}:{index}:{n}", rounds.sections)
                for n in range(rounds.chunks)
            ]
            for index, rounds in enumerate(record.rounds)
        ]

    async def search_many(
        self, queries: Sequence[Query], top_k: int, scope: ReleaseScope | None = None
    ) -> list[list[Hit]]:
        hits = self._rounds.pop(0)
        return [hits, *([] for _ in queries[1:])]


def hit(label: str, sections: Sequence[str]) -> Hit:
    return Hit(
        chunk_version_id=uuid.uuid5(NAMESPACE, label),
        release_id=uuid.uuid5(NAMESPACE, "release"),
        collection_id=uuid.uuid5(NAMESPACE, "collection"),
        document_key=label,
        ordinal=1,
        section_keys=list(sections[:1]),
        headings=["replay"],
        source="replay",
        title="replay",
        start_page=1,
        end_page=1,
        context_header="replay",
        chunk_text=f"text of {label}",
        embedding_text=f"text of {label}",
        fusion_score=0.5,
    )


def replayed(record: AnswerRecord) -> list[tuple[str, str]]:
    return [(step.kind, step.outcome) for step in record.steps]


def calls(record: AnswerRecord) -> dict[str, int]:
    return {role: usage.calls for role, usage in record.usage_by_role.items()}


def first_items(run_dir: Path) -> list[tuple[GoldenItem, AnswerRecord]]:
    answers = run_dir / ANSWERS_FILE
    if not answers.is_file():
        pytest.skip(f"no recorded answers in {run_dir}")
    records = JsonlStore(answers, AnswerRecord).latest()
    golden = {item.item_id: item for item in load_golden(GOLDEN_E2E_PATH)}
    chosen = [
        (golden[item_id], record)
        for item_id, record in sorted(records.items())
        if item_id in golden and record.error is None
    ]
    return chosen[:ITEMS]


def executor(run: dict[str, Any], record: AnswerRecord) -> BackendTurnExecutor:
    pipeline = {key: run["pipeline"][key] for key in ("rephrase", "judge_refine")}
    size = max((rounds.chunks for rounds in record.rounds), default=1) or 1
    return BackendTurnExecutor(
        graph=build_chat_graph(),
        llm=ReplayLlm(record),
        retrieval=RetrievalService(
            ReplayRetriever(record),
            NoopReranker(),
            RetrievalConfig(candidate_k=size, rerank_top_n=size),
        ),
        limits=BudgetLimits.model_validate(run["budget"]),
        pipeline=PipelineOptions(**pipeline),
        config="full",
    )


async def replay_run(run_dir: Path) -> None:
    run = json.loads((run_dir / RUN_FILE).read_text(encoding="utf-8"))
    pairs = first_items(run_dir)
    assert pairs
    for item, record in pairs:
        again = await executor(run, record).execute(item)
        assert replayed(again) == replayed(record), item.item_id
        assert again.search_queries == record.search_queries, item.item_id
        assert calls(again) == calls(record), item.item_id


async def test_full_run_replays_with_the_same_actions() -> None:
    await replay_run(RUN_DIR)
