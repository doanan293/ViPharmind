import json
from pathlib import Path

import pytest
from tests.legacy_bundle import export_legacy_bundle
from tests.retrieval.engine.test_load_index import FakeQdrant
from typer.testing import CliRunner

import pharma_lab.cli.commands.bundle as bundle_command
from pharma_lab.cli.app import app

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "rag_final_small"
runner = CliRunner()


def test_bundle_export_command_writes_a_valid_bundle(tmp_path: Path) -> None:
    output = tmp_path / "bundle"

    result = runner.invoke(
        app,
        [
            "--json",
            "bundle",
            "export",
            "--output",
            str(output),
            "--rag-final-dir",
            str(FIXTURE),
            "--glossary",
            str(FIXTURE / "term_glossary.json"),
            "--mappings",
            str(FIXTURE / "colloquial_mappings.json"),
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "complete"
    assert payload["details"] == {
        "documents": 4,
        "sections": 5,
        "chunks": payload["details"]["chunks"],
        "chunker_version": "chunker-v2",
        "skipped_sections": [],
    }
    assert payload["details"]["chunks"] > 0
    assert (output / "manifest.json").is_file()


def _export(output: Path) -> None:
    result = runner.invoke(
        app,
        [
            "bundle",
            "export",
            "--output",
            str(output),
            "--rag-final-dir",
            str(FIXTURE),
            "--glossary",
            str(FIXTURE / "term_glossary.json"),
            "--mappings",
            str(FIXTURE / "colloquial_mappings.json"),
        ],
    )
    assert result.exit_code == 0, result.output


def test_bundle_embed_command_uses_the_selected_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.bundle.test_embed import CacheFillingBackend

    import pharma_lab.cli.commands.bundle as bundle_command

    _export(tmp_path / "bundle")
    created: list[CacheFillingBackend] = []

    def kaggle_backend() -> CacheFillingBackend:
        backend = CacheFillingBackend()
        created.append(backend)
        return backend

    monkeypatch.setattr(bundle_command, "KaggleTextEmbeddingBackend", kaggle_backend)

    result = runner.invoke(
        app,
        [
            "--json",
            "bundle",
            "embed",
            "--bundle",
            str(tmp_path / "bundle"),
            "--backend",
            "kaggle",
            "--model",
            "qwen3-embedding:4b-q8_0",
            "--cache",
            str(tmp_path / "cache.jsonl"),
            "--work-dir",
            str(tmp_path / "work"),
            "--kaggle-account",
            "acc2",
            "--parallel",
            "3",
            "--drain",
        ],
    )

    assert result.exit_code == 0, result.output
    from pharma_lab.bundle.embed import collect_embedding_inputs
    from pharma_lab.bundle.files import read_bundle

    expected = len(collect_embedding_inputs(read_bundle(tmp_path / "bundle")))
    details = json.loads(result.output)["details"]
    assert expected >= 2
    assert (details["inputs"], details["vectors"]) == (expected, expected)
    assert created[0].requests[0].kaggle_account == "acc2"
    assert (created[0].requests[0].parallel, created[0].requests[0].drain) == (3, True)


def test_bundle_rechunk_command_writes_a_bundle_with_the_new_chunking(
    tmp_path: Path,
) -> None:
    export_legacy_bundle(tmp_path / "bundle")
    output = tmp_path / "sections"

    result = runner.invoke(
        app,
        [
            "--json",
            "bundle",
            "rechunk",
            "--bundle",
            str(tmp_path / "bundle"),
            "--out",
            str(output),
            "--collection",
            "formulary_sections",
            "--title",
            "Một chunk mỗi mục",
            "--target-chars",
            "1",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "complete"
    assert payload["details"] == {
        "collection": "formulary_sections",
        "target_chars": 1,
        "max_chars": 5600,
        "enrichment": True,
        "documents": 4,
        "chunks": 5,
        "chunker_version": "chunker-v2+t1",
    }
    manifest = json.loads((output / "manifest.json").read_text("utf-8"))
    assert manifest["chunking"] == {"target_chars": 1, "max_chars": 5600}
    assert manifest["schema_version"] == "knowledge-bundle/v2"


def test_bundle_embed_command_openrouter_embeds_with_the_given_dimension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.bundle.test_embed import REMOTE_DIMS, REMOTE_MODEL, FakeOpenRouter

    import pharma_lab.cli.commands.bundle as bundle_command
    from pharma_lab.models.embedding.service import OpenRouterTextEmbeddingBackend

    _export(tmp_path / "bundle")
    fake = FakeOpenRouter()
    monkeypatch.setattr(
        bundle_command,
        "OpenRouterTextEmbeddingBackend",
        lambda: OpenRouterTextEmbeddingBackend(fake.client),
    )
    command = [
        "--json",
        "bundle",
        "embed",
        "--bundle",
        str(tmp_path / "bundle"),
        "--backend",
        "openrouter",
        "--model",
        REMOTE_MODEL,
        "--cache",
        str(tmp_path / "cache.jsonl"),
        "--work-dir",
        str(tmp_path / "work"),
    ]

    missing = runner.invoke(app, command)
    done = runner.invoke(app, [*command, "--dimension", str(REMOTE_DIMS)])

    assert missing.exit_code != 0
    assert done.exit_code == 0, done.output
    details = json.loads(done.output)["details"]
    assert details["embeddings_file"] == "embeddings/qwen_qwen3_embedding_8b.jsonl"
    assert details["vectors"] > 0


BACKEND_BUNDLE = (
    Path(__file__).resolve().parents[4]
    / "services"
    / "backend"
    / "tests"
    / "fixtures"
    / "knowledge_bundle_small"
)


class _ClosableQdrant(FakeQdrant):
    async def close(self) -> None:
        return None


def _env_file(tmp_path: Path, model: str) -> Path:
    path = tmp_path / "lab.env"
    path.write_text(
        f"LAB_RETRIEVAL__EMBEDDING__MODEL={model}\n"
        "LAB_RETRIEVAL__EMBEDDING__DIMENSION=4\n"
        "LAB_RETRIEVAL__QDRANT_COLLECTION=chunks_cli\n",
        encoding="utf-8",
    )
    return path


def test_bundle_load_writes_the_bundle_vectors_to_qdrant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _ClosableQdrant()
    monkeypatch.setattr(bundle_command, "build_qdrant_client", lambda _: client)

    result = runner.invoke(
        app,
        [
            "--json",
            "bundle",
            "load",
            "--bundle",
            str(BACKEND_BUNDLE),
            "--env-file",
            str(_env_file(tmp_path, "fake-embedding-4d")),
        ],
    )

    assert result.exit_code == 0, result.output
    details = json.loads(result.output)["details"]
    assert details["points"] == sum(len(batch) for batch in client.upserts) > 0
    assert details["alias"] == "chunks_cli"
    assert details["model"] == "fake-embedding-4d"


def test_bundle_load_fails_clearly_without_vectors_for_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        bundle_command, "build_qdrant_client", lambda _: _ClosableQdrant()
    )

    result = runner.invoke(
        app,
        [
            "bundle",
            "load",
            "--bundle",
            str(BACKEND_BUNDLE),
            "--env-file",
            str(_env_file(tmp_path, "other-model")),
        ],
    )

    assert result.exit_code != 0
    assert "no 4-dimension vectors of other-model" in result.output
