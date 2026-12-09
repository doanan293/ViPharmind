import json

import pytest

from pharma_lab.common.settings import LabSettings
from pharma_lab.e2e.runs.kaggle.kernel_env import kernel_lab_env
from pharma_lab.e2e.runs.llm_presets import LLM_ROLES
from pharma_lab.models.llm.models import LlmRole


def env() -> dict[str, str]:
    return kernel_lab_env(
        llm_port=11434,
        rerank_port=11435,
        embedding_port=11436,
        qdrant_url="http://127.0.0.1:6333",
    )


def test_every_role_of_the_agent_is_listed() -> None:
    assert set(LLM_ROLES) == {role.name for role in LlmRole}


def test_every_role_runs_the_kernel_llm_without_thinking() -> None:
    values = env()

    for role in LLM_ROLES:
        prefix = f"LAB_LLM__ROLES__{role}__"
        assert values[prefix + "BASE_URL"] == "http://127.0.0.1:11434/v1"
        assert values[prefix + "MODEL"] == "qwen3.5:9b-q8_0"
        assert json.loads(values[prefix + "EXTRA_BODY"]) == {
            "chat_template_kwargs": {"enable_thinking": False}
        }
    assert values["LAB_LLM__TIMEOUT_SECONDS"] == "600"


def test_retrieval_points_at_the_kernel_servers_and_stores() -> None:
    values = env()

    assert values["LAB_RETRIEVAL__RERANK__PROTOCOL"] == "native_rerank"
    assert values["LAB_RETRIEVAL__RERANK__BASE_URL"] == "http://127.0.0.1:11435"
    assert values["LAB_RETRIEVAL__RERANK__MODEL"] == "qwen3-reranker:4b-q8_0"
    assert values["LAB_RETRIEVAL__EMBEDDING__BASE_URL"] == ("http://127.0.0.1:11436/v1")
    assert values["LAB_RETRIEVAL__EMBEDDING__MODEL"] == "qwen3-embedding:4b-q8_0"
    assert values["LAB_RETRIEVAL__EMBEDDING__DIMENSION"] == "2560"
    assert values["LAB_QDRANT__URL"] == "http://127.0.0.1:6333"


def test_the_embedding_model_and_its_dimension_follow_the_job() -> None:
    values = kernel_lab_env(
        llm_port=11434,
        rerank_port=11435,
        embedding_port=11436,
        qdrant_url="http://127.0.0.1:6333",
        embedding_model="qwen3-embedding:8b-q8_0",
        embedding_dimension=4096,
    )

    assert values["LAB_RETRIEVAL__EMBEDDING__MODEL"] == "qwen3-embedding:8b-q8_0"
    assert values["LAB_RETRIEVAL__EMBEDDING__DIMENSION"] == "4096"


def test_kernel_env_uses_lab_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    values = env()
    assert all(key.startswith("LAB_") for key in values)
    for key, value in values.items():
        monkeypatch.setenv(key, value)

    settings = LabSettings(_env_file=None)

    assert settings.llm.resolve(LlmRole.ANSWER).base_url == "http://127.0.0.1:11434/v1"
    assert settings.llm.timeout_seconds == 600
    assert settings.retrieval.rerank.base_url == "http://127.0.0.1:11435"
    assert settings.retrieval.embedding.dimension == 2560
    assert settings.qdrant.url == "http://127.0.0.1:6333"
