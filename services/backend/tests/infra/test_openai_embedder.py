from types import SimpleNamespace

import pytest

from pharma_agent.domain.retrieval.ports import RetrievalError
from pharma_agent.infra.retrieval.embedder import OpenAiEmbedder


def test_openai_embedder_exposes_model_and_dimension() -> None:
    embedder = OpenAiEmbedder(object(), model="qwen3-embedding:4b-q8_0", dimension=2560)
    assert (embedder.model, embedder.dimension) == ("qwen3-embedding:4b-q8_0", 2560)


class FakeEmbeddings:
    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.inputs: list[list[str]] = []
        self.models: list[str] = []

    async def create(self, *, model: str, input: list[str]) -> SimpleNamespace:
        self.models.append(model)
        self.inputs.append(list(input))
        data = [
            SimpleNamespace(index=i, embedding=[float(i)] * self.dimension)
            for i in range(len(input))
        ]
        return SimpleNamespace(data=list(reversed(data)))


async def test_embedder_returns_vectors_in_input_order_and_checks_dimension() -> None:
    embeddings = FakeEmbeddings(4)
    embedder = OpenAiEmbedder(
        SimpleNamespace(embeddings=embeddings), model="m", dimension=4
    )
    vectors = await embedder.embed(["a", "b"])
    assert vectors == [[0.0] * 4, [1.0] * 4]
    assert embeddings.models == ["m"]
    bad = OpenAiEmbedder(
        SimpleNamespace(embeddings=FakeEmbeddings(3)), model="m", dimension=4
    )
    with pytest.raises(RetrievalError, match="dimension"):
        await bad.embed(["a"])
