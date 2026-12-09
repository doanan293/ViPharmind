import json
from contextlib import AsyncExitStack
from types import SimpleNamespace

import pytest
from tests.domain.factories import make_hit
from tests.fakes import FakeLlm, FakeRetriever, build_deps

import ask
from pharma_agent.application.chat.graph import build_chat_graph
from pharma_agent.application.chat.runner import ChatTurnRunner
from pharma_agent.application.progress import EventType, ProgressEvent
from pharma_agent.domain.agent.budget import BudgetLimits
from pharma_agent.domain.agent.schemas import (
    Audience,
    Intent,
    JudgeDecision,
    JudgeOutcome,
    Language,
    RephraseResult,
)
from pharma_agent.domain.guardrail.models import LlmGuardVerdict
from pharma_agent.domain.llm.models import LlmRole
from pharma_agent.shared.settings import Settings


def fake_application(settings: Settings, _stack: AsyncExitStack) -> SimpleNamespace:
    """Stand-in for `ask.build_application`: a turn runner over scripted fakes.

    Args:
        settings: What the script loaded; the tests set the LLM key, so it is configured.
        _stack: Where real clients would register their close; the fakes have none.

    Returns:
        An object with the `runner` the script uses.
    """
    assert settings.llm.configured
    llm = FakeLlm()
    llm.script(
        LlmRole.GUARDRAIL, LlmGuardVerdict(is_attack=False, in_scope=True, reason="ok")
    )
    llm.script(
        LlmRole.REPHRASE,
        RephraseResult(
            standalone_query="Liều paracetamol",
            audience=Audience.GENERAL_PUBLIC,
            language=Language.VI,
            intent=Intent.PHARMA_QUESTION,
            subjects=[],
        ),
    )
    llm.script(
        LlmRole.JUDGE,
        JudgeDecision(
            decision=JudgeOutcome.ANSWER, gaps=[], reason="đủ", confidence=1.0
        ),
    )
    deps = build_deps(llm, FakeRetriever([make_hit("c1", fusion=0.9)]))
    runner = ChatTurnRunner(build_chat_graph(), deps, BudgetLimits())
    return SimpleNamespace(runner=runner)


def test_ask_streams_answer_and_citations(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ask, "build_application", fake_application)
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__API_KEY", "sk-test")
    assert ask.main(["Paracetamol uống bao nhiêu?"]) == 0
    out = capsys.readouterr().out
    assert "500 mg" in out
    assert "[1] Paracetamol > Liều dùng" in out
    assert "status: completed" in out


def test_ask_json_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ask, "build_application", fake_application)
    monkeypatch.setenv("PHARMA_LLM__DEFAULT__API_KEY", "sk-test")
    assert ask.main(["Paracetamol uống bao nhiêu?", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "completed" and payload["citations"][0]["index"] == 1
    assert payload["trace"]["usage"]["llm_calls"] == 4


def test_render_warns_when_the_turn_was_not_persisted(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ask._render(
        ProgressEvent(
            type=EventType.DONE, data={"status": "completed", "persisted": False}
        ),
        [],
    )
    assert "!! Không lưu được lượt hội thoại này." in capsys.readouterr().err

    ask._render(
        ProgressEvent(
            type=EventType.DONE, data={"status": "completed", "persisted": True}
        ),
        [],
    )
    assert capsys.readouterr().err == ""
