import importlib

import pytest

from pharma_lab.bundle.chunker import CHUNKER_VERSION, chunk_document
from pharma_lab.bundle.contract import (
    BUNDLE_SCHEMA_VERSION,
    MAX_CHUNK_CHARS,
    TARGET_CHUNK_CHARS,
    model_slug,
)

PUBLIC_MODULES = (
    "pharma_agent.infra.llm.openai_adapter",
    "pharma_agent.shared.settings",
)


@pytest.mark.parametrize("module", PUBLIC_MODULES)
def test_backend_public_module_imports(module: str) -> None:
    assert importlib.import_module(module).__name__ == module


def test_pinned_backend_names_have_expected_values() -> None:
    assert BUNDLE_SCHEMA_VERSION == "knowledge-bundle/v2"
    assert CHUNKER_VERSION == "chunker-v2"
    assert (TARGET_CHUNK_CHARS, MAX_CHUNK_CHARS) == (4200, 5600)
    assert model_slug("qwen3-embedding:4b-q8_0") == "qwen3_embedding_4b_q8_0"
    assert callable(chunk_document)
