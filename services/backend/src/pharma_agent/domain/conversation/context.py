from collections.abc import Sequence

from pharma_agent.domain.agent.run import RunStatus
from pharma_agent.domain.conversation.models import ConversationContext, Turn

# Turns whose answer is a refusal or an apology carry nothing to build on.
EXCLUDED_STATUSES = frozenset({RunStatus.BLOCKED, RunStatus.ERROR, RunStatus.TIMEOUT})


def context_for_rephrase(
    summary: str, turns: Sequence[Turn], *, max_turns: int = 4, max_chars: int = 4000
) -> ConversationContext:
    """Summary + the last usable turns, trimmed from the oldest turn until it fits max_chars."""
    summary = summary.strip()[:max_chars]
    usable = [t for t in turns if t.status not in EXCLUDED_STATUSES][-max_turns:]
    budget = max_chars - len(summary)
    while usable and sum(t.char_count() for t in usable) > budget:
        usable.pop(0)
    return ConversationContext(summary=summary, turns=usable)
