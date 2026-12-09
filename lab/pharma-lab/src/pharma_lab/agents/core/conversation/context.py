from pharma_lab.agents.core.conversation.models import ConversationContext


def query_with_history(question: str, context: ConversationContext) -> str:
    """The earlier user questions followed by this one: a conversational query with no rewrite."""
    return " ".join([*(t.user_text.strip() for t in context.turns), question.strip()])
