"""The parts of the backend's conversation models the agent uses."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Citation(BaseModel):
    """A cited chunk: the chunk version the model read, as published in one release."""

    model_config = ConfigDict(frozen=True)

    index: int
    chunk_version_id: UUID
    release_id: UUID
    source: str
    title: str
    section: str
    start_page: int | None
    end_page: int | None
    snippet: str


class Turn(BaseModel):
    """One user question and the assistant's answer, as context for later turns."""

    model_config = ConfigDict(frozen=True)

    user_text: str
    assistant_text: str
    status: str

    def char_count(self) -> int:
        """Characters of the question plus the answer."""
        return len(self.user_text) + len(self.assistant_text)


class ConversationContext(BaseModel):
    """What the model sees of earlier turns: a running summary and the recent turns."""

    model_config = ConfigDict(frozen=True)

    summary: str = ""
    turns: list[Turn] = Field(default_factory=list)
