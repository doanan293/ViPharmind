import asyncio
import uuid
from collections.abc import Sequence
from typing import override

from pharma_agent.domain.retrieval.models import (
    Hit,
    Query,
    QueryOrigin,
    ReleaseScope,
)
from pharma_agent.domain.retrieval.ports import Reranker, RetrievalError
from pharma_agent.domain.retrieval.service import RetrievalConfig, RetrievalService
from tests.domain.factories import chunk_uuid, make_hit


def hit(label: str, fusion: float) -> Hit:
    return make_hit(label, fusion=fusion, text=f"text {label}")


def ids(*labels: str) -> list[uuid.UUID]:
    return [chunk_uuid(label) for label in labels]


class FakeRetriever:
    def __init__(self, results: list[list[Hit]] | Exception) -> None:
        self.results = results
        self.calls: list[tuple[list[Query], int]] = []
        self.scopes: list[ReleaseScope | None] = []
        self.max_candidates: list[int | None] = []

    async def search_many(
        self,
        queries: Sequence[Query],
        top_k: int,
        scope: ReleaseScope | None = None,
        *,
        max_candidates: int | None = None,
    ) -> list[list[Hit]]:
        self.calls.append((list(queries), top_k))
        self.scopes.append(scope)
        self.max_candidates.append(max_candidates)
        if isinstance(self.results, Exception):
            raise self.results
        return [
            [h.model_copy(update={"matched_queries": [q.text]}) for h in hits]
            for q, hits in zip(queries, self.results, strict=True)
        ]


class FakeReranker(Reranker):
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.received: list[Hit] = []
        self.calls = 0

    @override
    async def rerank(self, query: str, hits: Sequence[Hit], top_n: int) -> list[Hit]:
        if self.fail:
            raise RetrievalError("rerank down")
        self.received = list(hits)
        self.calls += 1
        scored = [
            h.model_copy(update={"rerank_score": 1.0 / (i + 1)})
            for i, h in enumerate(reversed(list(hits)))
        ]
        return sorted(scored, key=lambda h: h.rerank_score or 0, reverse=True)[:top_n]


def queries(*texts: str) -> list[Query]:
    return [Query(text=t, origin=QueryOrigin.INITIAL) for t in texts]


async def test_search_dedupes_across_queries_then_reranks() -> None:
    retriever = FakeRetriever(
        [[hit("a", 0.9), hit("b", 0.5)], [hit("b", 0.7), hit("c", 0.4)]]
    )
    reranker = FakeReranker()
    service = RetrievalService(
        retriever,
        reranker,
        RetrievalConfig(candidate_k=5, rerank_top_n=2),
    )

    result = await service.search(queries("q1", "q2"), rerank_query="q1")

    assert retriever.calls[0][1] == 5
    assert sorted(h.chunk_version_id for h in reranker.received) == sorted(
        ids("a", "b", "c")
    )
    b = next(h for h in reranker.received if h.chunk_version_id == chunk_uuid("b"))
    assert b.fusion_score == 0.7 and b.matched_queries == ["q1", "q2"]
    assert len(result.items) == 2
    assert result.rerank_failed is False and result.error is None


async def test_rerank_failure_keeps_fusion_order() -> None:
    retriever = FakeRetriever([[hit("a", 0.9), hit("b", 0.5), hit("c", 0.1)]])
    service = RetrievalService(
        retriever,
        FakeReranker(fail=True),
        RetrievalConfig(candidate_k=5, rerank_top_n=2),
    )
    result = await service.search(queries("q1"), rerank_query="q1")
    assert [i.chunk_version_id for i in result.items] == ids("a", "b")
    assert result.rerank_failed is True


async def test_retriever_failure_is_reported_not_raised() -> None:
    service = RetrievalService(
        FakeRetriever(RetrievalError("qdrant down")),
        FakeReranker(),
        RetrievalConfig(),
    )
    result = await service.search(queries("q1"), rerank_query="q1")
    assert result.items == [] and result.error == "qdrant down"


async def test_candidate_pool_interleaves_queries_by_rank_and_caps_new_chunks() -> None:
    retriever = FakeRetriever(
        [
            [hit("a1", 0.9), hit("a2", 0.8), hit("a3", 0.7)],
            [hit("b1", 0.6), hit("a1", 0.5), hit("b2", 0.4)],
        ]
    )
    reranker = FakeReranker()
    service = RetrievalService(
        retriever,
        reranker,
        RetrievalConfig(candidate_k=3, rerank_top_n=2, rerank_candidates=4),
    )

    result = await service.search(queries("q1", "q2"), rerank_query="q")

    assert [h.chunk_version_id for h in reranker.received] == ids(
        "a1", "b1", "a2", "a3"
    )
    assert reranker.received[0].matched_queries == ["q1", "q2"]
    assert (result.rerank_scored, result.rerank_reused) == (4, 0)


async def test_known_scores_are_reused_instead_of_rescored() -> None:
    retriever = FakeRetriever([[hit("a", 0.9), hit("b", 0.5), hit("c", 0.1)]])
    reranker = FakeReranker()
    service = RetrievalService(
        retriever,
        reranker,
        RetrievalConfig(candidate_k=5, rerank_top_n=3),
    )

    result = await service.search(
        queries("q1"), rerank_query="q1", known_scores={chunk_uuid("b"): 0.75}
    )

    assert [h.chunk_version_id for h in reranker.received] == ids("a", "c")
    assert [(i.chunk_version_id, i.rerank_score) for i in result.items] == [
        (chunk_uuid("c"), 1.0),
        (chunk_uuid("b"), 0.75),
        (chunk_uuid("a"), 0.5),
    ]
    assert (result.rerank_scored, result.rerank_reused) == (2, 1)


async def test_reranker_is_not_called_when_every_candidate_is_known() -> None:
    reranker = FakeReranker(fail=True)
    service = RetrievalService(
        FakeRetriever([[hit("a", 0.9), hit("b", 0.5)]]),
        reranker,
        RetrievalConfig(candidate_k=5, rerank_top_n=2),
    )

    result = await service.search(
        queries("q1"),
        rerank_query="q1",
        known_scores={chunk_uuid("a"): 0.2, chunk_uuid("b"): 0.6},
    )

    assert reranker.calls == 0 and result.rerank_failed is False
    assert [i.chunk_version_id for i in result.items] == ids("b", "a")


SCOPE = {uuid.uuid4(): uuid.uuid4()}


def scoped_service(retriever: FakeRetriever) -> RetrievalService:
    return RetrievalService(
        retriever,
        FakeReranker(),
        RetrievalConfig(candidate_k=5, rerank_top_n=2),
    )


async def test_an_explicit_scope_reaches_the_retriever() -> None:
    retriever = FakeRetriever([[hit("a", 0.9)]])
    result = await scoped_service(retriever).search(
        queries("q"), rerank_query="q", scope=SCOPE
    )
    assert retriever.scopes == [SCOPE] and len(result.items) == 1


async def test_an_empty_scope_searches_nothing_and_is_not_an_error() -> None:
    retriever = FakeRetriever([[hit("a", 0.9)]])
    result = await scoped_service(retriever).search(
        queries("q"), rerank_query="q", scope={}
    )
    assert retriever.calls == []
    assert result.items == [] and result.error is None


async def test_without_a_scope_the_retriever_uses_its_default() -> None:
    retriever = FakeRetriever([[hit("a", 0.9)]])
    await scoped_service(retriever).search(queries("q"), rerank_query="q")
    assert retriever.scopes == [None]


class SlowRetriever(FakeRetriever):
    @override
    async def search_many(
        self,
        queries: Sequence[Query],
        top_k: int,
        scope: ReleaseScope | None = None,
        *,
        max_candidates: int | None = None,
    ) -> list[list[Hit]]:
        await asyncio.sleep(0.02)
        return await super().search_many(
            queries, top_k, scope, max_candidates=max_candidates
        )


class SlowReranker(FakeReranker):
    @override
    async def rerank(self, query: str, hits: Sequence[Hit], top_n: int) -> list[Hit]:
        await asyncio.sleep(0.02)
        return await super().rerank(query, hits, top_n)


async def test_search_reports_retrieval_and_rerank_seconds() -> None:
    service = RetrievalService(
        SlowRetriever([[hit("a", 0.9)]]),
        SlowReranker(),
        RetrievalConfig(candidate_k=5, rerank_top_n=2),
    )

    result = await service.search(queries("q1"), rerank_query="q1")

    assert result.retrieval_seconds >= 0.02
    assert result.rerank_seconds >= 0.02


async def test_rerank_seconds_are_zero_when_every_score_is_known() -> None:
    service = RetrievalService(
        FakeRetriever([[hit("a", 0.9)]]),
        SlowReranker(),
        RetrievalConfig(candidate_k=5, rerank_top_n=2),
    )

    result = await service.search(
        queries("q1"), rerank_query="q1", known_scores={chunk_uuid("a"): 0.5}
    )

    assert result.rerank_seconds == 0.0


async def test_the_retriever_is_asked_only_for_the_rerank_pool() -> None:
    retriever = FakeRetriever([[hit("a", 0.9)]])
    service = RetrievalService(
        retriever,
        FakeReranker(),
        RetrievalConfig(candidate_k=20, rerank_top_n=2, rerank_candidates=7),
    )
    await service.search(queries("q"), rerank_query="q")
    assert retriever.max_candidates == [7]
