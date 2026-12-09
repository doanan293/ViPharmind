import uuid

from pharma_agent.api.composition.health import HealthMonitor, corpus_check
from pharma_agent.domain.retrieval.ports import RetrievalError
from tests.corpus_memory import InMemoryVectorIndex, index_item

COLLECTION = uuid.uuid4()
RELEASE = uuid.uuid4()


class ReadyRetriever:
    def __init__(self, error: RetrievalError | None = None) -> None:
        self.error = error
        self.asked: list[tuple[str, int]] = []

    async def verify_corpus(
        self, *, embedding_model: str, dimension: int
    ) -> dict[uuid.UUID, uuid.UUID]:
        self.asked.append((embedding_model, dimension))
        if self.error is not None:
            raise self.error
        return {COLLECTION: RELEASE}


async def test_a_current_release_without_points_is_not_ready() -> None:
    check = corpus_check(
        ReadyRetriever(), InMemoryVectorIndex(), embedding_model="new", dimension=4
    )
    assert await check() is False


async def test_a_current_release_with_points_is_ready() -> None:
    index = InMemoryVectorIndex()
    item = index_item("Paracetamol").model_copy(update={"release_ids": [RELEASE]})
    await index.upsert([item], {item.embedding_text_sha256: [0.0] * 4})
    check = corpus_check(ReadyRetriever(), index, embedding_model="fake", dimension=4)
    assert await check() is True


async def test_a_retriever_that_is_not_ready_fails_the_check() -> None:
    check = corpus_check(
        ReadyRetriever(RetrievalError("no current release")),
        InMemoryVectorIndex(),
        embedding_model="fake",
        dimension=4,
    )
    assert await check() is False


async def test_results_are_cached_until_they_expire() -> None:
    now = [0.0]
    calls: list[int] = []

    async def counted() -> bool:
        calls.append(1)
        return True

    monitor = HealthMonitor(
        {"postgres": counted}, cache_seconds=5.0, clock=lambda: now[0]
    )
    assert await monitor.results() == {"postgres": True}
    now[0] = 4.9
    await monitor.results()
    assert len(calls) == 1
    now[0] = 5.0
    await monitor.results()
    assert len(calls) == 2
