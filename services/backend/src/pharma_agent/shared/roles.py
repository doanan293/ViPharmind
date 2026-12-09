"""Names that configuration and the domain share."""

from enum import StrEnum


class LlmRole(StrEnum):
    """Which step a model call serves; each role can be configured separately."""

    GUARDRAIL = "guardrail"
    REPHRASE = "rephrase"
    JUDGE = "judge"
    REFINE = "refine"
    ANSWER = "answer"
    SUMMARIZER = "summarizer"
