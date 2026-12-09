"""Wiring of the lab agent: the routing pipeline or the ReAct agent over the lab's ports.

It follows the backend's composition root (`api/composition/agent.py`) with two lab
choices: the budget and the guard thresholds come from `LabSettings.agent`, and the
caller builds the decision port (the backend builds a `SystemOneAdapter` itself).
"""

from typing import Literal

from langchain_core.language_models import BaseChatModel

from pharma_lab.agents.core.clock import SystemClock
from pharma_lab.agents.core.guardrail.service import GuardrailService
from pharma_lab.agents.core.tracing import TurnTracer
from pharma_lab.agents.decision.questions import GuardThresholds
from pharma_lab.agents.react.graph import build_react_graph
from pharma_lab.agents.routing.context import PipelineOptions, TurnDeps
from pharma_lab.agents.routing.graph import ChatGraph, build_chat_graph
from pharma_lab.agents.routing.runner import ChatTurnRunner
from pharma_lab.common.settings import LabSettings
from pharma_lab.models.llm.agent_model import agent_chat_model
from pharma_lab.models.llm.decision import DecisionPort
from pharma_lab.models.llm.models import LlmRole
from pharma_lab.models.llm.port import LlmPort
from pharma_lab.retrieval.engine.service import RetrievalService

GraphKind = Literal["routing", "react"]


def decision_roles(settings: LabSettings) -> frozenset[LlmRole]:
    """The roles the decision model serves; none when the LLM has no credentials.

    An injected LLM may run without credentials, and then no role can be resolved.
    """
    return settings.llm.decision_roles() if settings.llm.configured else frozenset()


def guard_thresholds(settings: LabSettings) -> GuardThresholds:
    """The guard thresholds of `settings.agent.guard`.

    Raises:
        ValueError: When the guard role's extra_body carries "thresholds", where the
            backend reads them: the lab would silently ignore a tuned value there.
    """
    if LlmRole.GUARDRAIL in decision_roles(settings):
        extra_body = settings.llm.resolve(LlmRole.GUARDRAIL).extra_body or {}
        if "thresholds" in extra_body:
            raise ValueError(
                "guard thresholds belong in LAB_AGENT__GUARD__* (block, review, scope, "
                "asks), not in the guardrail role's extra_body"
            )
    guard = settings.agent.guard
    return GuardThresholds(
        block=guard.block, review=guard.review, scope=guard.scope, asks=guard.asks
    )


def decision_ports(
    settings: LabSettings, decision: DecisionPort | None
) -> dict[LlmRole, DecisionPort]:
    """`decision` for every role the settings send to the decision model.

    Raises:
        ValueError: When a role uses the decision model and `decision` is None.
    """
    roles = decision_roles(settings)
    if not roles:
        return {}
    if decision is None:
        names = ", ".join(sorted(role.value for role in roles))
        raise ValueError(
            f"{names} use the decision model (provider systemone); pass a decision port"
        )
    return dict.fromkeys(roles, decision)


def agent_deps(
    settings: LabSettings,
    *,
    retrieval: RetrievalService,
    llm: LlmPort,
    decision: DecisionPort | None,
    agent_model: BaseChatModel | None = None,
) -> TurnDeps:
    """The ports of a chat turn, as the backend's composition root builds them.

    `agent_model` replaces the ReAct agent's ChatOpenAI built from the settings.
    """
    decisions = decision_ports(settings, decision)
    if agent_model is None and settings.llm.configured:
        agent_model = agent_chat_model(settings.llm)
    return TurnDeps(
        llm=llm,
        guardrail=GuardrailService(
            llm,
            decision=decisions.get(LlmRole.GUARDRAIL),
            thresholds=guard_thresholds(settings),
        ),
        retrieval=retrieval,
        clock=SystemClock(),
        decisions=decisions,
        agent_model=agent_model,
    )


def build_graph(graph: GraphKind) -> ChatGraph:
    """The compiled graph: the routing pipeline or the ReAct agent."""
    return build_react_graph() if graph == "react" else build_chat_graph()


def build_agent(
    settings: LabSettings,
    *,
    retrieval: RetrievalService,
    llm: LlmPort,
    decision: DecisionPort | None,
    graph: GraphKind,
    pipeline: PipelineOptions | None = None,
    agent_model: BaseChatModel | None = None,
    tracer: TurnTracer | None = None,
) -> ChatTurnRunner:
    """The chat agent over the given ports, with the budget of `settings.agent`."""
    deps = agent_deps(
        settings,
        retrieval=retrieval,
        llm=llm,
        decision=decision,
        agent_model=agent_model,
    )
    return ChatTurnRunner(
        build_graph(graph),
        deps,
        settings.agent.budget,
        tracer=tracer,
        pipeline=pipeline,
    )
