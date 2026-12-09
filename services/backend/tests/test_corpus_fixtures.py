import struct
from pathlib import Path

import pytest

from pharma_agent.domain.corpus.bundle import BlockKind, DocumentKind
from pharma_agent.domain.corpus.chunking import MAX_CHUNK_CHARS, section_text
from pharma_agent.domain.corpus.models import build_snapshot
from pharma_agent.domain.retrieval.ports import RetrievalError
from pharma_agent.infra.corpus.bundle_files import read_bundle
from tests.corpus_fixtures import (
    BRANDS_SECTION,
    COLLECTION_KEY,
    DOSAGE_SECTION,
    FIXTURE_DIR,
    INTERACTIONS_SECTION,
    LEAFLET_SECTION,
    PHARMACOLOGY_SECTION,
    small_bundle,
    small_bundle_embeddings,
    small_sections,
    with_renamed_documents,
    with_section_text,
    write_small_bundle,
)
from tests.fakes import (
    FAKE_EMBEDDING_DIMENSION,
    FAKE_EMBEDDING_MODEL,
    FakeEmbedder,
    fake_vector,
)


def _files(directory: Path) -> list[str]:
    return sorted(
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
    )


def test_committed_fixture_matches_the_generator(tmp_path: Path) -> None:
    target = tmp_path / "bundle"
    target.mkdir()
    write_small_bundle(target)
    assert read_bundle(target) == small_bundle(), (
        "stale fixture: run `uv run python -m tests.corpus_fixtures` and commit it"
    )
    assert _files(target) == _files(FIXTURE_DIR)


def test_fixture_covers_every_case_the_corpus_tests_need() -> None:
    bundle = small_bundle()
    sections = {section.key: section for section in small_sections()}
    assert bundle.manifest.schema_version == "knowledge-bundle/v2"
    assert bundle.manifest.chunk_count == len(bundle.chunks)
    assert {key for chunk in bundle.chunks for key in chunk.section_keys} == set(
        sections
    )
    assert sum(PHARMACOLOGY_SECTION in c.section_keys for c in bundle.chunks) > 1
    assert bundle.manifest.collection.key == COLLECTION_KEY
    assert [document.kind for document in bundle.documents] == [
        DocumentKind.DRUG_MONOGRAPH,
        DocumentKind.LEAFLET,
    ]
    assert {block.kind for block in sections[DOSAGE_SECTION].blocks} == {
        BlockKind.PROSE
    }
    assert len(section_text(sections[PHARMACOLOGY_SECTION])) > MAX_CHUNK_CHARS
    assert sections[INTERACTIONS_SECTION].blocks[0].kind is BlockKind.TABLE
    assert sections[BRANDS_SECTION].blocks[0].kind is BlockKind.INDEX_ENTRIES
    assert [mapping.section_keys for mapping in bundle.colloquial_mappings] == [
        [LEAFLET_SECTION]
    ]
    assert [entry.term for entry in bundle.glossary] == ["NSAID", "G6PD"]
    (embedding_file,) = bundle.manifest.embeddings
    assert (embedding_file.model, embedding_file.dims) == (
        FAKE_EMBEDDING_MODEL,
        FAKE_EMBEDDING_DIMENSION,
    )
    assert embedding_file.file == "embeddings/fake_embedding_4d.jsonl"
    vectors = small_bundle_embeddings(FAKE_EMBEDDING_MODEL, FAKE_EMBEDDING_DIMENSION)
    assert set(vectors) == {chunk.embedding_text_sha256 for chunk in bundle.chunks}


def test_with_section_text_changes_only_that_chunk() -> None:
    bundle = small_bundle()
    edited = with_section_text(bundle, DOSAGE_SECTION, "Ghi chú mới.")
    changed = [
        (before, after)
        for before, after in zip(bundle.chunks, edited.chunks, strict=True)
        if before != after
    ]
    ((before, after),) = changed
    assert DOSAGE_SECTION in before.section_keys
    assert after.chunk_text.endswith("\n\nGhi chú mới.")
    assert after.chunk_version_id != before.chunk_version_id
    assert build_snapshot(edited).chunks
    with pytest.raises(KeyError):
        with_section_text(bundle, "drug:missing:section", "x")


def test_with_renamed_documents_keeps_the_chunks_valid() -> None:
    bundle = small_bundle()
    renamed = with_renamed_documents(bundle, "-v2")
    assert {chunk.document_key for chunk in renamed.chunks} == {
        f"{document.key}-v2" for document in bundle.documents
    }
    snapshot = build_snapshot(renamed)
    assert not {c.id for c in snapshot.chunks} & {
        c.id for c in build_snapshot(bundle).chunks
    }


async def test_fake_embedder_is_deterministic_and_float32_exact() -> None:
    embedder = FakeEmbedder()
    first = await embedder.embed(["a", "b"])
    second = await embedder.embed(["a"])
    assert first[0] == second[0] == fake_vector("a")
    assert len(first[1]) == FAKE_EMBEDDING_DIMENSION
    packed = struct.pack("<4f", *first[1])
    assert list(struct.unpack("<4f", packed)) == first[1]
    assert embedder.batches == [["a", "b"], ["a"]]
    assert (embedder.model, embedder.dimension) == ("fake-embedding-4d", 4)


async def test_fake_embedder_fails_on_the_requested_batch() -> None:
    embedder = FakeEmbedder(fail_on_batch=2)
    await embedder.embed(["a"])
    with pytest.raises(RetrievalError):
        await embedder.embed(["b"])
    assert embedder.batches == [["a"], ["b"]]
