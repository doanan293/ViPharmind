"""Wiring of the lab retrieval engine: Qdrant, the bundle reader, embedder and reranker.

It follows the backend's retrieval wiring with the Postgres reader replaced by
`BundleCorpusReader`; Qdrant comes from `LabSettings.qdrant`.
"""

from dataclasses import dataclass

from openai import AsyncOpenAI
from qdrant_client import AsyncQdrantClient

from pharma_lab.bundle.contract import KnowledgeBundle
from pharma_lab.common.settings import LabSettings
from pharma_lab.models.llm.client import build_async_openai
from pharma_lab.retrieval.engine.bundle_reader import BundleCorpusReader
from pharma_lab.retrieval.engine.ports import Embedder, Reranker
from pharma_lab.retrieval.engine.qdrant_retriever import (
    OpenAiEmbedder,
    QdrantRetriever,
    retriever_from_settings,
)
from pharma_lab.retrieval.engine.rerankers import build_reranker
from pharma_lab.retrieval.engine.service import RetrievalConfig, RetrievalService


@dataclass
class RetrievalEngine:
    """Retrieval over Qdrant and one bundle; release the clients with `aclose`."""

    service: RetrievalService
    retriever: QdrantRetriever
    reader: BundleCorpusReader
    embedder: Embedder
    reranker: Reranker
    qdrant: AsyncQdrantClient
    embed_client: AsyncOpenAI | None

    async def aclose(self) -> None:
        """Close the Qdrant, embedding and reranker clients."""
        await self.qdrant.close()
        if self.embed_client is not None:
            await self.embed_client.close()
        close_reranker = getattr(self.reranker, "aclose", None)
        if close_reranker is not None:
            await close_reranker()


def build_qdrant_client(settings: LabSettings) -> AsyncQdrantClient:
    """The Qdrant client `settings.qdrant` describes."""
    return AsyncQdrantClient(
        url=settings.qdrant.url,
        api_key=settings.qdrant.api_key,
        timeout=int(settings.qdrant.timeout_seconds),
        check_compatibility=settings.qdrant.check_compatibility,
    )


def retrieval_config(settings: LabSettings) -> RetrievalConfig:
    """Candidate and rerank counts of the retrieval service, from `settings.retrieval`."""
    retrieval = settings.retrieval
    return RetrievalConfig(
        candidate_k=retrieval.candidate_k,
        rerank_top_n=retrieval.rerank.top_n,
        rerank_candidates=retrieval.rerank.max_candidates,
    )


def build_engine(
    settings: LabSettings,
    bundle: KnowledgeBundle,
    *,
    embedder: Embedder | None = None,
) -> RetrievalEngine:
    """Build retrieval over `bundle` from settings.

    Pass `embedder` to replace the OpenAI-compatible query embedder (the evaluation
    injects a cached one).
    """
    retrieval = settings.retrieval
    embed_client: AsyncOpenAI | None = None
    if embedder is not None:
        query_embedder = embedder
    else:
        embed_client = build_async_openai(
            api_key=retrieval.embedding.api_key,
            base_url=retrieval.embedding.base_url,
            timeout=retrieval.embedding.timeout_seconds,
            max_retries=retrieval.embedding.max_retries,
            traced=settings.langfuse.enabled,
        )
        query_embedder = OpenAiEmbedder(
            embed_client,
            model=retrieval.embedding.model,
            dimension=retrieval.embedding.dimension,
        )
    qdrant = build_qdrant_client(settings)
    reader = BundleCorpusReader(bundle)
    retriever = retriever_from_settings(settings, qdrant, query_embedder, reader)
    reranker = build_reranker(retrieval.rerank)
    service = RetrievalService(retriever, reranker, retrieval_config(settings))
    return RetrievalEngine(
        service=service,
        retriever=retriever,
        reader=reader,
        embedder=query_embedder,
        reranker=reranker,
        qdrant=qdrant,
        embed_client=embed_client,
    )
