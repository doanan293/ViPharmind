import json

import httpx2
import pytest
from openai import AsyncOpenAI
from openai.types import ReasoningEffort
from tests.e2e.judging.test_judge_service import grounded
from tests.e2e.llm_fakes import ScriptedLlm

from pharma_lab.agents.judge.llm_adapter import JudgeBackendLlm
from pharma_lab.agents.judge.openai_compatible import OpenAiCompatibleJudge
from pharma_lab.agents.judge.port import JudgeError
from pharma_lab.e2e.judging.structured import (
    FactCheck,
    KeyFactJudgement,
    StructuredJudge,
)
from pharma_lab.models.llm.models import LlmRole


class Endpoint:
    """An OpenAI-compatible server answering every request with one fixed completion."""

    def __init__(self, content: str | None, status: int = 200) -> None:
        self.content = content
        self.status = status
        self.requests: list[dict] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        if self.status != 200:
            return httpx2.Response(self.status, json={"error": {"message": "boom"}})
        return httpx2.Response(
            200,
            json={
                "id": "c1",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-x",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": self.content},
                    }
                ],
                "usage": {
                    "prompt_tokens": 40,
                    "completion_tokens": 9,
                    "total_tokens": 49,
                    "completion_tokens_details": {"reasoning_tokens": 2},
                },
            },
        )

    def judge(self, reasoning: ReasoningEffort | None = None) -> OpenAiCompatibleJudge:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle))
        client = AsyncOpenAI(
            api_key="k",
            base_url="http://judge.test/v1",
            http_client=http,
            max_retries=0,
        )
        return OpenAiCompatibleJudge(client, "gpt-x", reasoning)


async def test_openai_judge_matches_existing_judge_output() -> None:
    expected = KeyFactJudgement(facts=[FactCheck(index=1, verdict="supported")])
    scripted = ScriptedLlm()
    scripted.script(LlmRole.JUDGE, expected)
    endpoint = Endpoint(expected.model_dump_json())

    via_backend = await StructuredJudge(
        JudgeBackendLlm(endpoint.judge("low"))
    ).key_facts(grounded(), "Tối đa 4 g/ngày.")
    via_port = await StructuredJudge(scripted).key_facts(grounded(), "Tối đa 4 g/ngày.")

    assert via_backend == via_port == ["supported"]
    request = endpoint.requests[0]
    assert request["model"] == "gpt-x"
    assert request["reasoning_effort"] == "low"
    assert request["response_format"]["json_schema"]["strict"] is True


async def test_openai_judge_reports_tokens() -> None:
    call = await Endpoint('{"a": 1}').judge().complete("p", {"type": "object"})

    assert (call.input_tokens, call.output_tokens, call.reasoning_tokens) == (40, 9, 2)
    assert call.model == "gpt-x"


async def test_openai_judge_errors_are_judge_errors() -> None:
    with pytest.raises(JudgeError):
        await Endpoint(None, status=500).judge().complete("p", {})
    with pytest.raises(JudgeError, match="no content"):
        await Endpoint("").judge().complete("p", {})
