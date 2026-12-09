from pathlib import Path

import pytest
from tests.retrieval.engine.test_load_index import FakeQdrant

from pharma_lab.common.settings import (
    EmbeddingSettings,
    LabSettings,
    RetrievalSettings,
)
from pharma_lab.e2e.runs.kaggle.kernel_index import index_bundle

BUNDLE = (
    Path(__file__).resolve().parents[6]
    / "services"
    / "backend"
    / "tests"
    / "fixtures"
    / "knowledge_bundle_small"
)
MODEL = "fake-embedding-4d"


def _settings(model: str) -> LabSettings:
    return LabSettings(
        retrieval=RetrievalSettings(
            embedding=EmbeddingSettings(model=model, dimension=4),
            qdrant_collection="chunks_kernel",
        )
    )


async def test_index_bundle_loads_the_bundle_vectors_behind_the_alias() -> None:
    client = FakeQdrant()

    written = await index_bundle(BUNDLE, _settings(MODEL), client)

    assert written == sum(len(batch) for batch in client.upserts) > 0
    (alias,) = client.alias_changes
    assert alias.create_alias.alias_name == "chunks_kernel"


async def test_index_bundle_refuses_a_model_the_bundle_has_no_vectors_for() -> None:
    with pytest.raises(ValueError, match="no 4-dimension vectors"):
        await index_bundle(BUNDLE, _settings("other-model"), FakeQdrant())
