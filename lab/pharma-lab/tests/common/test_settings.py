import pytest

from pharma_lab.common.settings import LabSettings

# Read once from the backend `Settings()` (code defaults merged with settings.yaml) and the
# backend's default `GuardThresholds`, with an empty environment and no `.env`.
FROZEN_BACKEND_DEFAULTS: dict[str, object] = {
    "llm": {
        "default": {
            "provider": None,
            "base_url": None,
            "api_key": None,
            "model": None,
            "reasoning_effort": None,
            "extra_body": None,
            "max_output_tokens": None,
            "max_tokens_param": None,
        },
        "roles": {},
        "timeout_seconds": 60.0,
        "max_retries": 2,
        "decision_timeout_seconds": 10.0,
        "decision_total_seconds": 30.0,
    },
    "retrieval": {
        "qdrant_collection": "chunks_current",
        "collections": ["formulary"],
        "mode": "hybrid",
        "prefetch_k": 50,
        "rrf_k": 2,
        "candidate_k": 20,
        "max_concurrent_searches": 3,
        "embedding": {
            "base_url": "http://localhost:11434/v1",
            "api_key": "llama",
            "model": "qwen3-embedding:4b-q8_0",
            "dimension": 2560,
            "timeout_seconds": 60.0,
            "max_retries": 2,
        },
        "rerank": {
            "protocol": "native_rerank",
            "base_url": "http://localhost:11435",
            "api_key": None,
            "model": "qwen3-reranker:4b-q8_0",
            "top_n": 5,
            "max_candidates": 40,
            "timeout_seconds": 120.0,
            "max_concurrent": 2,
        },
    },
    "qdrant": {
        "url": "http://localhost:6333",
        "api_key": None,
        "timeout_seconds": 30.0,
        "check_compatibility": True,
        "on_disk_vectors": False,
    },
    "agent": {
        "budget": {
            "max_search_rounds": 3,
            "max_llm_calls": 10,
            "max_tokens": 40000,
            "max_evidence_chars": 60000,
            "deadline_seconds": 90.0,
        },
        "guard": {"block": 0.7, "review": 0.35, "scope": 0.5, "asks": 0.5},
    },
    "langfuse": {
        "public_key": None,
        "secret_key": None,
        "host": "https://cloud.langfuse.com",
    },
}


def test_lab_settings_defaults_match_frozen_backend_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("LAB_RETRIEVAL__RRF_K", "PHARMA_RETRIEVAL__RRF_K"):
        monkeypatch.delenv(name, raising=False)

    settings = LabSettings(_env_file=None)

    assert settings.model_dump(mode="json") == FROZEN_BACKEND_DEFAULTS


def test_lab_settings_reads_lab_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_RETRIEVAL__RRF_K", "60")
    monkeypatch.setenv("PHARMA_RETRIEVAL__RRF_K", "7")
    monkeypatch.setenv("PHARMA_RETRIEVAL__PREFETCH_K", "7")

    settings = LabSettings(_env_file=None)

    assert settings.retrieval.rrf_k == 60
    assert settings.retrieval.prefetch_k == 50
