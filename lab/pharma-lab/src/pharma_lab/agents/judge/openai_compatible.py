"""Judge on any OpenAI-compatible chat endpoint (OpenRouter, the local proxy)."""

from __future__ import annotations

import time

from openai import AsyncOpenAI, OpenAIError
from openai.types import ReasoningEffort

from pharma_lab.agents.judge.port import JudgeCall, JudgeError

SCHEMA_NAME = "judgement"


class OpenAiCompatibleJudge:
    """Sends the prompt as one user message with a strict JSON-schema response format."""

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._reasoning_effort = reasoning_effort

    async def complete(self, prompt: str, schema: dict) -> JudgeCall:
        """Return the model's JSON text for `prompt`.

        Raises:
            JudgeError: On an API error or an empty answer.
        """
        started = time.monotonic()
        try:
            completion = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": SCHEMA_NAME,
                        "schema": schema,
                        "strict": True,
                    },
                },
                reasoning_effort=self._reasoning_effort,
            )
        except OpenAIError as error:
            raise JudgeError(f"{self._model}: {error}") from error
        text = completion.choices[0].message.content if completion.choices else None
        if not text:
            raise JudgeError(f"{self._model}: the model returned no content")
        usage = completion.usage
        details = usage.completion_tokens_details if usage else None
        return JudgeCall(
            text=text,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            reasoning_tokens=(details.reasoning_tokens or 0) if details else 0,
            cost_usd=0.0,
            seconds=time.monotonic() - started,
            model=completion.model or self._model,
        )
