"""The judge backend contract: every backend returns the same record for one call."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class JudgeError(Exception):
    """A judge call failed or returned nothing usable.

    It is an error, never a score: a failed call must not be counted as a zero.
    """


@dataclass(frozen=True)
class JudgeCall:
    """The answer of one judge call and what it used."""

    text: str
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    # List-price or reported cost of the call in US dollars; 0.0 when the backend reports none.
    cost_usd: float
    seconds: float
    model: str


class JudgeBackend(Protocol):
    """Asks a model for one JSON document that follows a JSON Schema."""

    async def complete(self, prompt: str, schema: dict) -> JudgeCall:
        """Return the model's JSON text for `prompt`. Raises `JudgeError`."""
        ...
