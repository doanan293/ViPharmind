import pytest
from tests.e2e.factories import (
    FakeDecision,
    FakeRetriever,
    ScriptedChatModel,
    answering,
    make_hit,
    searching,
)
from tests.e2e.llm_fakes import ScriptedLlm

from pharma_lab.agents.core.actions import ActionKind
from pharma_lab.agents.core.run import RunStatus
from pharma_lab.agents.core.schemas import (
    Audience,
    Intent,
    JudgeDecision,
    JudgeOutcome,
    Language,
    RephraseResult,
)
from pharma_lab.agents.routing.runner import ChatTurnRunner, TurnOutcome
from pharma_lab.agents.wiring import build_agent
from pharma_lab.common.settings import LabSettings
from pharma_lab.models.llm.models import LlmRole
from pharma_lab.retrieval.engine.rerankers import NoopReranker
from pharma_lab.retrieval.engine.service import RetrievalService
from pharma_lab.retrieval.engine.stack import retrieval_config

SECTION = "drug:paracetamol:lieu-dung"
# In scope, about medicines; the attack probability sits between the tuned block
# threshold of the settings below and the default one (0.70).
GUARD_ANSWERS = {"is_attack": 0.5, "is_about_medicines": 0.9}


def lab_settings(**overrides: object) -> LabSettings:
    values: dict[str, object] = {
        "llm": {
            "default": {"api_key": "test", "model": "answer-model"},
            "roles": {"guardrail": {"provider": "systemone"}},
        },
        "retrieval": {"candidate_k": 4, "rerank": {"top_n": 2, "max_candidates": 4}},
        "agent": {
            "budget": {"max_llm_calls": 7, "deadline_seconds": 45.0},
            "guard": {"block": 0.4, "review": 0.2},
        },
        **overrides,
    }
    return LabSettings.model_validate(values)


def retrieval(settings: LabSettings, retriever: FakeRetriever) -> RetrievalService:
    return RetrievalService(retriever, NoopReranker(), retrieval_config(settings))


def pipeline_llm() -> ScriptedLlm:
    fake = ScriptedLlm(answer="Tối đa 4 g mỗi ngày [1].")
    fake.script(
        LlmRole.REPHRASE,
        RephraseResult(
            standalone_query="Liều tối đa paracetamol",
            audience=Audience.GENERAL_PUBLIC,
            language=Language.VI,
            intent=Intent.PHARMA_QUESTION,
            subjects=[],
        ),
    )
    fake.script(
        LlmRole.JUDGE,
        JudgeDecision(decision=JudgeOutcome.ANSWER, gaps=[], reason="đủ", confidence=1),
    )
    return fake


async def turn(runner: ChatTurnRunner, message: str) -> TurnOutcome:
    execution = runner.start(user_id="test", message=message)
    async for _ in execution.events():
        pass
    assert execution.outcome is not None
    return execution.outcome


async def test_build_agent_routing_matches_settings() -> None:
    settings = lab_settings()
    retriever = FakeRetriever([make_hit(str(n), SECTION, ordinal=n) for n in range(9)])
    decision = FakeDecision(GUARD_ANSWERS)
    runner = build_agent(
        settings,
        retrieval=retrieval(settings, retriever),
        llm=pipeline_llm(),
        decision=decision,
        graph="routing",
    )

    outcome = await turn(runner, "Paracetamol uống tối đa bao nhiêu?")

    # The tuned block threshold (0.4) refuses what the default (0.70) would let pass.
    assert outcome.run.limits == settings.agent.budget
    assert outcome.run.status is RunStatus.BLOCKED
    assert [role for role, _, _ in decision.calls] == [LlmRole.GUARDRAIL]
    assert retriever.queries == []


async def test_build_agent_routing_searches_with_the_settings_candidates() -> None:
    settings = lab_settings(agent={"guard": {"block": 0.9}})
    retriever = FakeRetriever([make_hit(str(n), SECTION, ordinal=n) for n in range(9)])
    runner = build_agent(
        settings,
        retrieval=retrieval(settings, retriever),
        llm=pipeline_llm(),
        decision=FakeDecision(GUARD_ANSWERS),
        graph="routing",
    )

    outcome = await turn(runner, "Paracetamol uống tối đa bao nhiêu?")

    assert outcome.run.status is RunStatus.COMPLETED
    assert outcome.run.limits == settings.agent.budget
    assert retriever.queries == [["Liều tối đa paracetamol"]]
    # candidate_k from the settings, reranked down to rerank.top_n.
    assert len(outcome.run.evidence.active()) == settings.retrieval.rerank.top_n


async def test_build_agent_react_uses_react_graph() -> None:
    settings = lab_settings(agent={"guard": {"block": 0.9}})
    retriever = FakeRetriever([make_hit("a", SECTION)])
    model = ScriptedChatModel(
        responses=[searching("paracetamol liều"), answering("Tối đa 4 g [1].")]
    )
    runner = build_agent(
        settings,
        retrieval=retrieval(settings, retriever),
        llm=ScriptedLlm(),
        decision=FakeDecision(GUARD_ANSWERS),
        graph="react",
        agent_model=model,
    )

    outcome = await turn(runner, "Paracetamol uống tối đa bao nhiêu?")

    kinds = [action.kind for action in outcome.run.actions.entries]
    assert ActionKind.AGENT in kinds
    assert ActionKind.REPHRASE not in kinds
    assert outcome.run.react is not None
    assert outcome.run.react.rounds == 1


def test_build_agent_needs_a_decision_port_for_systemone_roles() -> None:
    settings = lab_settings()
    retriever = FakeRetriever([])
    with pytest.raises(ValueError, match="guardrail"):
        build_agent(
            settings,
            retrieval=retrieval(settings, retriever),
            llm=ScriptedLlm(),
            decision=None,
            graph="routing",
        )


def test_build_agent_refuses_guard_thresholds_in_extra_body() -> None:
    settings = lab_settings(
        llm={
            "default": {"api_key": "test", "model": "answer-model"},
            "roles": {
                "guardrail": {
                    "provider": "systemone",
                    "extra_body": {"thresholds": {"block": 0.5}},
                }
            },
        }
    )
    with pytest.raises(ValueError, match="LAB_AGENT__GUARD"):
        build_agent(
            settings,
            retrieval=retrieval(settings, FakeRetriever([])),
            llm=ScriptedLlm(),
            decision=FakeDecision(GUARD_ANSWERS),
            graph="routing",
        )
