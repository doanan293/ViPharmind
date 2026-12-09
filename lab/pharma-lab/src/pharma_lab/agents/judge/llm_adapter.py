"""Lets the structured judges run on any `JudgeBackend`."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from pydantic import BaseModel, ValidationError

from pharma_lab.agents.judge.port import JudgeBackend, JudgeCall, JudgeError
from pharma_lab.models.llm.models import (
    ChatMessage,
    LlmRole,
    LlmUsage,
    StreamDelta,
)
from pharma_lab.models.llm.port import LlmError


class JudgeBackendLlm:
    """An `LlmPort` whose `structured` calls go through a judge backend.

    The judge prompts are a system and a user message; the backend takes one prompt, so
    the messages are joined in order. Judges never stream.
    """

    def __init__(self, backend: JudgeBackend) -> None:
        self._backend = backend
        self.calls: list[JudgeCall] = []

    async def structured[T: BaseModel](
        self, role: LlmRole, messages: Sequence[ChatMessage], schema: type[T]
    ) -> tuple[T, LlmUsage]:
        """Return a validated `schema` instance from the backend. Raises LlmError."""
        prompt = "\n\n".join(message.content for message in messages)
        try:
            call = await self._backend.complete(prompt, schema.model_json_schema())
        except JudgeError as error:
            raise LlmError(f"{role.value}: {error}") from error
        self.calls.append(call)
        try:
            parsed = schema.model_validate_json(call.text)
        except ValidationError as error:
            raise LlmError(
                f"{role.value}: output does not match {schema.__name__}"
            ) from error
        return parsed, LlmUsage(
            prompt_tokens=call.input_tokens,
            completion_tokens=call.output_tokens,
            reasoning_tokens=call.reasoning_tokens,
        )

    def stream(
        self, role: LlmRole, messages: Sequence[ChatMessage]
    ) -> AsyncIterator[StreamDelta]:
        """Judges do not stream."""
        raise NotImplementedError("a judge backend does not stream")
