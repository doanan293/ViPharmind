"""Embeddings through an OpenAI-compatible /v1/embeddings endpoint."""

from collections.abc import Sequence
from typing import Any

from pharma_agent.domain.retrieval.ports import RetrievalError


class OpenAiEmbedder:
    """Embeddings through an OpenAI-compatible /v1/embeddings endpoint (OpenRouter, llama.cpp)."""

    def __init__(self, client: Any, *, model: str, dimension: int) -> None:
        """Embed with `model` through `client`; vectors must have `dimension` values."""
        self._client = client
        self._model = model
        self._dimension = dimension

    @property
    def model(self) -> str:
        """The embedding model name."""
        return self._model

    @property
    def dimension(self) -> int:
        """The configured vector dimension."""
        return self._dimension

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in input order.

        Raises:
            RetrievalError: When the request fails or returns the wrong number or
                size of vectors.
        """
        if not texts:
            return []
        try:
            response = await self._client.embeddings.create(
                model=self._model, input=list(texts)
            )
        except Exception as exc:
            raise RetrievalError(f"embedding request failed: {exc}") from exc
        ordered = sorted(response.data, key=lambda item: item.index)
        vectors = [list(item.embedding) for item in ordered]
        if len(vectors) != len(texts):
            raise RetrievalError(
                f"embedding returned {len(vectors)} vectors for {len(texts)} inputs"
            )
        for vector in vectors:
            if len(vector) != self._dimension:
                raise RetrievalError(
                    f"embedding dimension {len(vector)} != configured {self._dimension}"
                )
        return vectors
