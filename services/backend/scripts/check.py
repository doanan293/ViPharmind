"""Check the LLM, corpus, embedding and reranker settings: `scripts/check.py`."""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from contextlib import AsyncExitStack

from _env import build_parser, load_settings, say
from pharma_agent.api.composition.agent import build_retrieval_service
from pharma_agent.domain.llm.models import LlmRole
from pharma_agent.domain.retrieval.models import Hit
from pharma_agent.shared.settings import Settings

logger = logging.getLogger(__name__)


def _llm_status(settings: Settings) -> tuple[str, bool, str]:
    if not settings.llm.configured:
        return ("llm", False, "missing PHARMA_LLM__DEFAULT__API_KEY")
    try:
        models = {settings.llm.resolve(role).model for role in LlmRole}
    except ValueError as exc:
        return ("llm", False, str(exc))
    return ("llm", True, ", ".join(sorted(models)))


async def _check(settings: Settings) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = [_llm_status(settings)]
    embedding = settings.retrieval.embedding
    async with AsyncExitStack() as stack:
        retrieval = build_retrieval_service(settings, stack)
        try:
            await retrieval.retriever.verify_corpus(
                embedding_model=embedding.model, dimension=embedding.dimension
            )
            results.append(
                (
                    "corpus",
                    True,
                    f"{settings.retrieval.qdrant_collection} ({embedding.model}, {embedding.dimension} dims), "
                    f"current release for {', '.join(settings.retrieval.collections)}",
                )
            )
        except Exception as exc:  # a diagnostic: every failure is a line, never a crash
            logger.debug("check step failed", exc_info=True)
            results.append(("corpus", False, f"CORPUS_NOT_READY: {exc}"))
        try:
            vectors = await retrieval.embedder.embed(["kiểm tra"])
            results.append(
                ("embedding", True, f"{embedding.model} -> {len(vectors[0])} dims")
            )
        except Exception as exc:  # a diagnostic: every failure is a line, never a crash
            logger.debug("check step failed", exc_info=True)
            results.append(("embedding", False, str(exc)))
        try:
            ranked = await retrieval.reranker.rerank(
                "liều paracetamol", [_PROBE_HIT], top_n=1
            )
            results.append(
                (
                    "rerank",
                    True,
                    f"{settings.retrieval.rerank.protocol} score {ranked[0].rerank_score}",
                )
            )
        except Exception as exc:  # a diagnostic: every failure is a line, never a crash
            logger.debug("check step failed", exc_info=True)
            results.append(("rerank", False, str(exc)))
    return results


_PROBE_ID = uuid.UUID(int=0)
_PROBE_HIT = Hit(
    chunk_version_id=_PROBE_ID,
    release_id=_PROBE_ID,
    collection_id=_PROBE_ID,
    document_key="probe",
    ordinal=1,
    section_keys=["probe:lieu-dung"],
    headings=["Liều dùng"],
    source="probe",
    title="Paracetamol",
    start_page=None,
    end_page=None,
    context_header="Paracetamol > Liều dùng",
    chunk_text="Người lớn 500 mg",
    embedding_text="Paracetamol > Liều dùng\n\nNgười lớn 500 mg",
)


def main(argv: Sequence[str] | None = None) -> int:
    """Print one OK/ERR line per check; exit 1 when any failed."""
    args = build_parser(
        "Check LLM, corpus (Qdrant and current release), embedding and reranker"
    ).parse_args(argv)
    results = asyncio.run(_check(load_settings(args.env_file)))
    for name, ok, detail in results:
        say(f"{'OK ' if ok else 'ERR'} {name}: {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
