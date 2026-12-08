"""Per-turn limits, configured in `Settings` and enforced by the domain."""

from pydantic import BaseModel, ConfigDict


class BudgetLimits(BaseModel):
    """Per-turn limits on search rounds, LLM calls, tokens, evidence and time."""

    model_config = ConfigDict(frozen=True)

    max_search_rounds: int = 3
    max_llm_calls: int = 10
    max_tokens: int = 40_000
    max_evidence_chars: int = 60_000
    deadline_seconds: float = 90.0
