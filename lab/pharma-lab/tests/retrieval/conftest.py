from pathlib import Path

import pytest

from pharma_lab.common.artifacts.manifest import sha256_file
from pharma_lab.models.runtime.catalog import require_model
from pharma_lab.retrieval.benchmark.relevance_judgments import (
    judgments_path,
    write_judgments,
)
from pharma_lab.retrieval.rerank.rerank_score_cache import RerankScoreCache
from pharma_lab.retrieval.runs.retrieval_candidate_artifact import (
    CandidateArtifactReader,
    build_candidate_artifact,
)
from pharma_lab.retrieval.runs.retrieval_types import RetrievalCandidate
from pharma_lab.retrieval.runs.run_workspace import RunIdentity, RunWorkspace


class OneCandidateRetriever:
    def search(self, query: str, *, limit: int):
        del query, limit
        return [
            RetrievalCandidate(
                chunk_id="chunk-1",
                score=0.75,
                rank=1,
                source="test",
                payload={"chunk_id": "chunk-1", "section_id": "section-1"},
                document_text="candidate document",
            )
        ]


class TwoCandidateRetriever:
    def search(self, query: str, *, limit: int):
        del query, limit
        return [
            RetrievalCandidate(
                chunk_id="chunk-1",
                score=0.75,
                rank=1,
                source="test",
                payload={"chunk_id": "chunk-1", "section_id": "section-1"},
                document_text="candidate document",
            ),
            RetrievalCandidate(
                chunk_id="chunk-2",
                score=0.5,
                rank=2,
                source="test",
                payload={"chunk_id": "chunk-2", "section_id": "section-2"},
                document_text="second candidate document",
            ),
        ]


def _query_text(query: str, queries: tuple[str, ...]) -> str:
    return "test query" if len(queries) == 1 else f"test query {query}"


def _create_run(
    tmp_path: Path,
    retriever: object,
    candidate_k: int,
    queries: tuple[str, ...] = ("query-1",),
) -> Path:
    evaluation_path = tmp_path / "evaluation.jsonl"
    evaluation_path.write_text(
        "".join(
            f'{{"query_id":"{query}","query":"{_query_text(query, queries)}",'
            '"relevant_section_ids":["section-1"]}\n'
            for query in queries
        ),
        encoding="utf-8",
    )
    write_judgments(
        [], evaluation_path=evaluation_path, output_path=judgments_path(evaluation_path)
    )
    identity = RunIdentity(
        evaluation_path=str(evaluation_path),
        evaluation_sha256=sha256_file(evaluation_path),
        collection_name="collection",
        embedding_model="embeddinggemma:300m-q8_0",
        query_embeddings_sha256="query-cache",
        retriever="hybrid",
        candidate_k=candidate_k,
        rrf_k=2,
        limit=None,
        prefetch_k=candidate_k,
    )
    root = tmp_path / "run"
    workspace = RunWorkspace.open_or_create(root, identity)
    artifact = build_candidate_artifact(
        rows=[{"query_id": q, "query": _query_text(q, queries)} for q in queries],
        retriever=retriever,
        output_path=root / "candidates" / "candidates.jsonl",
        identity={"evaluation_sha256": identity.evaluation_sha256},
        candidate_k=candidate_k,
    )
    workspace.record_candidates(artifact)
    return root


@pytest.fixture
def complete_run(tmp_path: Path) -> Path:
    return _create_run(tmp_path, OneCandidateRetriever(), 1)


@pytest.fixture
def three_query_run(tmp_path: Path) -> Path:
    return _create_run(
        tmp_path, OneCandidateRetriever(), 1, ("query-1", "query-2", "query-3")
    )


@pytest.fixture
def two_candidate_run(tmp_path: Path) -> Path:
    return _create_run(tmp_path, TwoCandidateRetriever(), 2)


@pytest.fixture
def candidate_bundle(complete_run: Path):
    from pharma_lab.common.artifacts.bundle import load_bundle

    return load_bundle(
        complete_run / "candidates",
        expected_type="retrieval_candidates",
        require_complete=True,
    )


@pytest.fixture
def complete_rerank_cache(tmp_path: Path, candidate_bundle):
    model = "qwen3-reranker:0.6b-q8_0"
    spec = require_model(model)
    assert spec.rerank_contract is not None
    contract = spec.rerank_contract.sha256
    cache = RerankScoreCache(
        tmp_path / "rerank-cache.jsonl",
        model_sha256=spec.sha256,
        request_contract_sha256=contract,
    )
    row = next(iter(CandidateArtifactReader.from_data_path(candidate_bundle.data_path)))
    item = row["candidates"][0]
    candidate = RetrievalCandidate(
        chunk_id=item["chunk_id"],
        score=float(item["retrieval_score"]),
        rank=int(item["retrieval_rank"]),
        source=str(item["source"]),
        payload=dict(item["payload"]),
        document_text=str(item["document_text"]),
        document_hash=str(item["document_hash"]),
    )
    cache.set(
        model,
        {"query_id": row["query_id"], "query": row["query"]},
        candidate,
        0.9,
        protocol=spec.reranker_protocol,
    )
    return cache
