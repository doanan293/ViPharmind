from collections.abc import Sequence
from types import SimpleNamespace

import pytest

import check
from pharma_agent.domain.retrieval.ports import RetrievalError
from pharma_agent.infra.retrieval.llama_cpp_reranker import NoopReranker
from pharma_agent.shared.settings import Settings


def test_check_reports_corpus_embedding_and_rerank(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Retriever:
        async def verify_corpus(self, *, embedding_model: str, dimension: int) -> None:
            raise RetrievalError(
                "0 of 1 collections in formulary have a current release"
                f" for {embedding_model} ({dimension} dims)"
            )

    class Embedder:
        def __init__(self, dimension: int) -> None:
            self.dimension = dimension

        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            return [[0.0] * self.dimension for _ in texts]

    closed: list[bool] = []

    async def aclose() -> None:
        closed.append(True)

    embedders: list[Embedder] = []

    def build_stack(settings: Settings) -> SimpleNamespace:
        embedders.append(Embedder(settings.retrieval.embedding.dimension))
        return SimpleNamespace(
            retriever=Retriever(),
            embedder=embedders[-1],
            reranker=NoopReranker(),
            aclose=aclose,
        )

    monkeypatch.setattr(check, "build_retrieval_service", build_stack)
    code = check.main([])
    out = capsys.readouterr().out
    assert code == 1
    assert "ERR corpus: CORPUS_NOT_READY: 0 of 1 collections" in out
    assert "OK  embedding:" in out
    assert f"-> {embedders[0].dimension} dims" in out
    assert "OK  rerank:" in out
    assert closed == [True]


def test_check_reports_unexpected_failures_and_keeps_going(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A diagnostic command: Postgres down (a raw OSError) is a failed line, not a crash."""

    class Retriever:
        async def verify_corpus(self, *, embedding_model: str, dimension: int) -> None:
            raise ConnectionRefusedError(
                111, f"Connection refused ({embedding_model}, {dimension})"
            )

    class Embedder:
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise OSError(f"embedding server unreachable ({len(texts)} texts)")

    class Reranker:
        async def rerank(self, query: str, hits: object, top_n: int) -> object:
            raise RuntimeError(
                f"reranker returned garbage for {query!r} ({hits}, {top_n})"
            )

    async def aclose() -> None:
        return None

    def build_stack(_settings: Settings) -> SimpleNamespace:
        return SimpleNamespace(
            retriever=Retriever(),
            embedder=Embedder(),
            reranker=Reranker(),
            aclose=aclose,
        )

    monkeypatch.setattr(check, "build_retrieval_service", build_stack)
    code = check.main([])
    out = capsys.readouterr().out
    assert code == 1
    assert "ERR corpus: CORPUS_NOT_READY:" in out
    assert "Connection refused" in out
    assert "ERR embedding: embedding server unreachable" in out
    assert "ERR rerank: reranker returned garbage" in out
