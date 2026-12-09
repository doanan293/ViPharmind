"""Fakes shared by the E2E tests."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage, ToolCall, UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import Field

from pharma_lab.models.llm.decision import Decision, NoulQuestion
from pharma_lab.models.llm.models import LlmRole
from pharma_lab.retrieval.engine.models import Hit, Query, ReleaseScope
from pharma_lab.retrieval.engine.rerankers import NoopReranker
from pharma_lab.retrieval.engine.service import RetrievalConfig, RetrievalService


class ScriptedChatModel(BaseChatModel):
    """The ReAct agent's model: returns the scripted AIMessages in order."""

    responses: list[AIMessage] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted-chat"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.responses.pop(0))])


AGENT_USAGE = UsageMetadata(input_tokens=200, output_tokens=20, total_tokens=220)


def searching(query: str, call_id: str = "c1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            ToolCall(
                name="search_corpus",
                args={"query": query},
                id=call_id,
                type="tool_call",
            )
        ],
        usage_metadata=AGENT_USAGE,
    )


def answering(text: str) -> AIMessage:
    return AIMessage(content=text, usage_metadata=AGENT_USAGE)


NAMESPACE = uuid.UUID("0f5c1d0e-7a8b-4c3d-9e2f-1a2b3c4d5e6f")
RELEASE = uuid.uuid5(NAMESPACE, "release")


def make_hit(
    label: str, section_key: str, *, ordinal: int = 1, score: float = 0.5
) -> Hit:
    return Hit(
        chunk_version_id=uuid.uuid5(NAMESPACE, label),
        release_id=RELEASE,
        collection_id=uuid.uuid5(NAMESPACE, "collection"),
        document_key="drug:paracetamol",
        ordinal=ordinal,
        section_keys=[section_key],
        headings=["Liều dùng"],
        source="Dược thư Quốc gia Việt Nam",
        title="Paracetamol",
        start_page=1,
        end_page=1,
        context_header="Paracetamol > Liều dùng",
        chunk_text=f"text of {label}",
        embedding_text=f"text of {label}",
        fusion_score=score,
    )


class FakeRetriever:
    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits
        self.queries: list[list[str]] = []

    async def search_many(
        self, queries: Sequence[Query], top_k: int, scope: ReleaseScope | None = None
    ) -> list[list[Hit]]:
        # Evaluation runs have no user, so the harness never passes a scope.
        assert scope is None
        self.queries.append([query.text for query in queries])
        return [list(self.hits[:top_k]) for _ in queries]


def retrieval_service(retriever: FakeRetriever) -> RetrievalService:
    return RetrievalService(
        retriever, NoopReranker(), RetrievalConfig(candidate_k=5, rerank_top_n=3)
    )


class FakeDecision:
    """Scripted decision model: returns the given answers or raises the given error."""

    def __init__(self, answers: dict[str, float] | Exception) -> None:
        self.answers = answers
        self.calls: list[
            tuple[LlmRole, dict[str, object], dict[str, NoulQuestion]]
        ] = []

    async def decide(
        self,
        role: LlmRole,
        state: Mapping[str, object],
        questions: Mapping[str, NoulQuestion],
    ) -> Decision:
        self.calls.append((role, dict(state), dict(questions)))
        if isinstance(self.answers, Exception):
            raise self.answers
        return Decision(
            answers=self.answers,
            model="jev-1.13.0",
            input_tokens=300,
            seconds=0.2,
            raw={"answers": {}},
        )
