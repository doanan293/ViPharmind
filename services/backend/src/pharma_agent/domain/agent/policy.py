"""Business limits of one agent run: LLM calls kept in reserve and sizes of what is kept."""

# A rephrase runs only when it still leaves this many calls: judge + answer + one spare.
RESERVED_CALLS = 3
# Refining costs its own call, and the new search round must still be judged and answered.
MIN_CALLS_FOR_REFINE = 3
# Term hints from the active evidence that the refine prompt receives.
MAX_REFINE_TERM_HINTS = 10
# Characters of a failure's detail kept on the run (logs and traces read it).
MAX_ERROR_DETAIL_CHARS = 500
