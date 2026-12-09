from pharma_agent.domain.llm.models import (
    ChatMessage,
    ChatRole,
    LlmRole,
    LlmUsage,
)


def test_usage_adds_token_counts() -> None:
    total = LlmUsage(prompt_tokens=10, completion_tokens=5) + LlmUsage(
        prompt_tokens=1, completion_tokens=2
    )
    assert total == LlmUsage(prompt_tokens=11, completion_tokens=7)
    assert total.total_tokens == 18


def test_chat_message_is_immutable_value_object() -> None:
    message = ChatMessage(role=ChatRole.USER, content="hi")
    assert ChatMessage.model_config.get("frozen") is True
    assert {message, ChatMessage(role=ChatRole.USER, content="hi")} == {message}


def test_llm_roles_cover_every_pipeline_step() -> None:
    assert {role.value for role in LlmRole} == {
        "guardrail",
        "rephrase",
        "judge",
        "refine",
        "answer",
        "summarizer",
    }


def test_usage_adds_reasoning_tokens() -> None:
    total = LlmUsage(
        prompt_tokens=1, completion_tokens=5, reasoning_tokens=2
    ) + LlmUsage(completion_tokens=3, reasoning_tokens=1)
    assert total.reasoning_tokens == 3
    assert total.completion_tokens == 8


def test_normalized_usage_bills_reasoning_reported_only_in_the_total() -> None:
    usage = LlmUsage.normalized(prompt=100, completion=20, total=170, reasoning=0)
    assert usage == LlmUsage(prompt_tokens=100, completion_tokens=70)


def test_normalized_usage_keeps_completion_when_it_already_counts_reasoning() -> None:
    usage = LlmUsage.normalized(prompt=100, completion=50, total=150, reasoning=30)
    assert usage == LlmUsage(
        prompt_tokens=100, completion_tokens=50, reasoning_tokens=30
    )


def test_normalized_usage_without_a_total_keeps_the_completion() -> None:
    usage = LlmUsage.normalized(prompt=100, completion=20, total=0, reasoning=0)
    assert usage == LlmUsage(prompt_tokens=100, completion_tokens=20)
