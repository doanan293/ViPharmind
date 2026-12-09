"""Builds the corpus import and release services with resources they own.

Used by `python scripts/corpus.py ...`, which runs outside the HTTP container: it opens its own
database engine, Qdrant client and embedding client from Settings and closes them on exit.
"""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from pharma_agent.api.composition.clients import (
    open_database,
    open_embedder,
    open_qdrant,
)
from pharma_agent.api.composition.collections import build_collection_service
from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.corpus.import_bundle import ImportKnowledgeBundle
from pharma_agent.application.corpus.service import CorpusService
from pharma_agent.domain.corpus.ports import Embedder, VectorIndex
from pharma_agent.domain.shared.clock import SystemClock
from pharma_agent.infra.persistence.postgres.corpus_repository import (
    PostgresCorpusRepository,
)
from pharma_agent.infra.retrieval.qdrant_index import QdrantVectorIndex
from pharma_agent.shared.settings import Settings

# A CLI run needs one connection at a time plus one for gc savepoint retries.
CORPUS_POOL_SIZE = 2


@dataclass
class CorpusServices:
    """The corpus services and the index and embedder they share."""

    importer: ImportKnowledgeBundle
    releases: CorpusService
    collections: CollectionService
    index: VectorIndex
    embedder: Embedder


@asynccontextmanager
async def open_corpus_services(
    settings: Settings,
    *,
    embedder: Embedder | None = None,
    alias: str | None = None,
) -> AsyncGenerator[CorpusServices]:
    """Open resources and yield the services; everything is closed on exit.

    `embedder` replaces the OpenAI-compatible embedder built from settings (tests and the
    E2E server pass `FakeEmbedder`); the Qdrant collection follows its model and dimension.
    `alias` is the Qdrant alias imports write. It defaults to
    `settings.retrieval.qdrant_collection`, the alias retrieval reads, so both sides always
    agree; the E2E server passes its own alias.
    """
    async with AsyncExitStack() as stack:
        database = open_database(settings, stack, pool_size=CORPUS_POOL_SIZE)
        qdrant = open_qdrant(settings, stack)
        if embedder is None:
            embedder = open_embedder(settings, stack, traced=False)
        repository = PostgresCorpusRepository(database.sessions)
        index = QdrantVectorIndex(
            qdrant,
            model=embedder.model,
            dimension=embedder.dimension,
            alias=alias if alias is not None else settings.retrieval.qdrant_collection,
            on_disk_vectors=settings.qdrant.on_disk_vectors,
        )
        clock = SystemClock()
        corpus = settings.corpus
        yield CorpusServices(
            importer=ImportKnowledgeBundle(
                repository,
                index,
                embedder,
                clock,
                embed_batch_size=corpus.embed_batch_size,
                embed_max_concurrent=corpus.embed_max_concurrent,
            ),
            releases=CorpusService(
                repository,
                index,
                embedder,
                clock,
                embed_batch_size=corpus.embed_batch_size,
                embed_max_concurrent=corpus.embed_max_concurrent,
            ),
            collections=build_collection_service(
                settings, database.sessions, index=index, clock=clock
            ),
            index=index,
            embedder=embedder,
        )
