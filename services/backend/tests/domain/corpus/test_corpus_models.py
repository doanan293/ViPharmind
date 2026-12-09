import uuid

import pytest

from pharma_agent.domain.corpus.bundle import ChunkRecord, KnowledgeBundle
from pharma_agent.domain.corpus.chunking import CHUNKER_VERSION
from pharma_agent.domain.corpus.identity import (
    CORPUS_NAMESPACE,
    chunk_version_id,
    sha256_hex,
)
from pharma_agent.domain.corpus.models import (
    CorpusImportError,
    Release,
    ReleaseStatus,
    Visibility,
    build_snapshot,
    bundle_digest,
    collection_id_for,
    document_id_for,
    identity_chunker_version,
    releases_to_retire,
)
from pharma_agent.domain.corpus.ports import Embedder
from pharma_agent.domain.retrieval.models import ColloquialMapping, TermAnnotation
from tests.corpus_fixtures import (
    DOSAGE_SECTION,
    LEAFLET,
    LEAFLET_SECTION,
    PARACETAMOL,
    PHARMACOLOGY_SECTION,
    embedding_texts,
    small_bundle,
    small_bundle_embeddings,
    small_sections,
    with_section_text,
    with_sections,
)
from tests.fakes import (
    FAKE_EMBEDDING_DIMENSION,
    FAKE_EMBEDDING_MODEL,
    NOW,
    FakeEmbedder,
)


def test_snapshot_maps_the_fixture_to_rows() -> None:
    bundle = small_bundle()
    snapshot = build_snapshot(bundle)

    assert snapshot.collection.id == collection_id_for("formulary")
    # A bundle carries no owner: imported as is, it is the public system corpus.
    assert snapshot.collection.visibility is Visibility.PUBLIC
    assert snapshot.collection.is_system
    assert snapshot.collection.current_release_id is None
    assert [document.key for document in snapshot.documents] == [PARACETAMOL, LEAFLET]
    assert not hasattr(snapshot, "sections")
    assert len(snapshot.chunks) == len(snapshot.release_chunks) >= 2
    assert {chunk.chunker_version for chunk in snapshot.chunks} == {CHUNKER_VERSION}
    assert snapshot.chunker_version == CHUNKER_VERSION
    assert snapshot.bundle_digest == bundle_digest(bundle)

    document_ids = {document.key: document.id for document in snapshot.documents}
    chunks = {chunk.id: chunk for chunk in snapshot.chunks}
    assert {chunk.document_id for chunk in snapshot.chunks} == set(
        document_ids.values()
    )
    # Every section of the bundle lands in a chunk of its document; a section longer
    # than MAX_CHUNK_CHARS spans several chunks that each name it.
    placed = {key for chunk in snapshot.chunks for key in chunk.section_keys}
    assert placed == {section.key for section in small_sections()}
    assert sum(PHARMACOLOGY_SECTION in c.section_keys for c in snapshot.chunks) > 1
    placements = {(p.document_id, p.ordinal) for p in snapshot.release_chunks}
    assert len(placements) == len(snapshot.release_chunks)
    for placement in snapshot.release_chunks:
        chunk = chunks[placement.chunk_version_id]
        assert (chunk.document_id, chunk.ordinal) == (
            placement.document_id,
            placement.ordinal,
        )
    dosage = next(c for c in snapshot.chunks if DOSAGE_SECTION in c.section_keys)
    assert dosage.context_header.startswith("Paracetamol > ")
    assert "Liều lượng và cách dùng" in dosage.headings
    leaflet = next(c for c in snapshot.chunks if LEAFLET_SECTION in c.section_keys)
    assert leaflet.colloquial is not None and leaflet.colloquial.key == "panadol-extra"

    assert set(embedding_texts(snapshot)) == set(
        small_bundle_embeddings(FAKE_EMBEDDING_MODEL, FAKE_EMBEDDING_DIMENSION)
    )
    stats = snapshot.stats()
    assert stats.documents == 2
    assert not hasattr(stats, "sections")
    assert not hasattr(stats, "section_revisions")
    assert (stats.glossary_entries, stats.colloquial_mappings) == (2, 1)
    assert stats.chunks == len(snapshot.release_chunks)
    assert stats.embeddings_computed == stats.points_upserted == 0


def test_snapshot_ids_are_deterministic_and_follow_content() -> None:
    first = build_snapshot(small_bundle())
    assert build_snapshot(small_bundle()) == first

    edited = build_snapshot(
        with_section_text(small_bundle(), DOSAGE_SECTION, "Ghi chú mới.")
    )
    chunks_before = {c.id: c for c in first.chunks}
    chunks_after = {c.id: c for c in edited.chunks}
    untouched_before = {
        c.id for c in first.chunks if DOSAGE_SECTION not in c.section_keys
    }
    untouched_after = {
        c.id for c in edited.chunks if DOSAGE_SECTION not in c.section_keys
    }
    assert untouched_before == untouched_after
    assert set(chunks_before) != set(chunks_after)
    assert [c.ordinal for c in first.release_chunks] == [
        c.ordinal for c in edited.release_chunks
    ]


def test_bundle_digest_tracks_content_not_embeddings() -> None:
    bundle = small_bundle()
    digest = bundle_digest(bundle)
    assert len(digest) == 64
    assert bundle_digest(bundle.model_copy(update={"embeddings": {}})) == digest
    assert (
        bundle_digest(with_section_text(bundle, DOSAGE_SECTION, "Ghi chú.")) != digest
    )


def test_snapshot_rejects_unknown_document_reference() -> None:
    bundle = small_bundle()
    broken = bundle.model_copy(
        update={
            "chunks": [
                bundle.chunks[0].model_copy(update={"document_key": "drug:missing"})
            ]
        }
    )
    with pytest.raises(CorpusImportError, match="drug:missing"):
        build_snapshot(broken)


def test_identity_helpers_are_uuid5_in_the_corpus_namespace() -> None:
    collection_id = collection_id_for("formulary")
    document_id = document_id_for(collection_id, PARACETAMOL)
    assert collection_id == uuid.uuid5(CORPUS_NAMESPACE, "collection\x1fformulary")
    assert document_id == uuid.uuid5(
        CORPUS_NAMESPACE, f"document\x1f{collection_id}\x1f{PARACETAMOL}"
    )


def _release(number: int, status: ReleaseStatus = ReleaseStatus.READY) -> Release:
    return Release(
        id=uuid.uuid4(),
        collection_id=collection_id_for("formulary"),
        number=number,
        status=status,
        bundle_digest="0" * 64,
        chunker_version=CHUNKER_VERSION,
        embedding_model=FAKE_EMBEDDING_MODEL,
        created_at=NOW,
    )


def test_releases_to_retire_keeps_current_and_newest() -> None:
    r1, r3, r4, r5 = _release(1), _release(3), _release(4), _release(5)
    r2 = _release(2, ReleaseStatus.RETIRED)
    releases = [r1, r2, r3, r4, r5]
    assert releases_to_retire(releases, r1.id, keep=2) == [r3]
    assert releases_to_retire(releases, r1.id, keep=0) == [r5, r4, r3]
    assert releases_to_retire(releases, None, keep=10) == []
    with pytest.raises(ValueError, match="keep"):
        releases_to_retire(releases, None, keep=-1)


async def test_fake_embedder_satisfies_the_embedder_port() -> None:
    embedder: Embedder = FakeEmbedder()
    assert (embedder.model, embedder.dimension) == (FAKE_EMBEDDING_MODEL, 4)
    assert len((await embedder.embed(["x"]))[0]) == embedder.dimension


def test_the_same_document_in_two_collections_gets_its_own_chunk_versions() -> None:
    bundle = small_bundle()
    manifest = bundle.manifest.model_copy(
        update={
            "collection": bundle.manifest.collection.model_copy(
                update={"key": "org-formulary"}
            )
        }
    )
    relabelled = bundle.model_copy(update={"manifest": manifest})
    # Chunk ids are scoped to the collection: the same chunks under another key are
    # refused, and chunking again for that collection gives other ids.
    with pytest.raises(CorpusImportError, match="chunk_version_id"):
        build_snapshot(relabelled)
    other = build_snapshot(with_sections(relabelled, small_sections()))
    first = build_snapshot(bundle)

    assert not {c.id for c in first.chunks} & {c.id for c in other.chunks}
    other_documents = {d.id for d in other.documents}
    assert {c.document_id for c in other.chunks} <= other_documents


def test_identical_text_in_two_sections_keeps_both_chunks() -> None:
    sections = small_sections()
    dosage = next(s for s in sections if s.key == DOSAGE_SECTION)
    long_block = dosage.blocks[0].model_copy(
        update={"markdown": "Liều nhắc lại. " * 300}
    )
    copies = [
        dosage.model_copy(
            update={
                "key": f"{DOSAGE_SECTION}-{n}",
                "ordinal": 90 + n,
                "blocks": [long_block],
            }
        )
        for n in (1, 2)
    ]
    snapshot = build_snapshot(with_sections(small_bundle(), [*sections, *copies]))

    holders = [c for c in snapshot.chunks if c.section_keys[0].endswith(("-1", "-2"))]
    assert holders[0].chunk_text == holders[1].chunk_text
    assert len({c.id for c in holders}) == 2
    assert len(snapshot.chunks) == len(snapshot.release_chunks)


def test_bundle_digest_tracks_the_chunker_version() -> None:
    bundle = small_bundle()
    manifest = bundle.manifest.model_copy(
        update={"chunker_version": f"{CHUNKER_VERSION}+t1"}
    )

    assert bundle_digest(bundle.model_copy(update={"manifest": manifest})) != (
        bundle_digest(bundle)
    )


def test_chunk_ids_use_the_chunker_name_without_research_switches() -> None:
    bundle = small_bundle()
    manifest = bundle.manifest.model_copy(
        update={"chunker_version": f"{CHUNKER_VERSION}+t1+m6000"}
    )

    snapshot = build_snapshot(bundle.model_copy(update={"manifest": manifest}))

    assert identity_chunker_version("chunker-v2+t1+plain") == "chunker-v2"
    assert snapshot.chunker_version == "chunker-v2+t1+m6000"
    assert {chunk.chunker_version for chunk in snapshot.chunks} == {
        "chunker-v2+t1+m6000"
    }


def _hand_made_chunk(ordinal: int) -> ChunkRecord:
    """A chunk no chunker would make, with a valid sha and id."""
    section_keys = [f"{PARACETAMOL}:viet-tay"]
    chunk_text = "## Viết tay\n\nĐoạn này do người soạn, không qua bộ chia."
    embedding_text = f"Paracetamol > Viết tay\n\n{chunk_text}"
    document_id = document_id_for(collection_id_for("formulary"), PARACETAMOL)
    return ChunkRecord(
        chunk_version_id=chunk_version_id(
            document_id, section_keys, chunk_text, embedding_text, CHUNKER_VERSION
        ),
        document_key=PARACETAMOL,
        ordinal=ordinal,
        section_keys=section_keys,
        headings=["Viết tay"],
        chunk_text=chunk_text,
        context_header="Paracetamol > Viết tay",
        embedding_text=embedding_text,
        embedding_text_sha256=sha256_hex(embedding_text),
        start_page=7,
        end_page=8,
        term_annotations=[],
        colloquial=None,
    )


def test_snapshot_takes_chunks_without_chunking() -> None:
    bundle = small_bundle()
    hand_made = _hand_made_chunk(ordinal=99)
    with_hand_made = bundle.model_copy(update={"chunks": [*bundle.chunks, hand_made]})

    snapshot = build_snapshot(with_hand_made)

    rows = {chunk.id: chunk for chunk in snapshot.chunks}
    assert list(rows) == [record.chunk_version_id for record in with_hand_made.chunks]
    for record in with_hand_made.chunks:
        row = rows[record.chunk_version_id]
        assert row.model_dump(exclude={"id", "document_id", "chunker_version"}) == (
            record.model_dump(exclude={"chunk_version_id", "document_key"})
        )
        assert row.document_id == document_id_for(
            snapshot.collection.id, record.document_key
        )
    assert rows[hand_made.chunk_version_id].chunk_text == hand_made.chunk_text
    assert snapshot.chunker_version == bundle.manifest.chunker_version


def _replace_chunk(
    bundle: KnowledgeBundle, index: int, **changes: object
) -> KnowledgeBundle:
    chunks = list(bundle.chunks)
    chunks[index] = chunks[index].model_copy(update=changes)
    return bundle.model_copy(update={"chunks": chunks})


def test_snapshot_rejects_edited_embedding_text() -> None:
    bundle = small_bundle()
    chunk = bundle.chunks[0]
    edited = _replace_chunk(bundle, 0, embedding_text=chunk.embedding_text + " sửa tay")

    with pytest.raises(CorpusImportError) as caught:
        build_snapshot(edited)

    message = str(caught.value)
    assert "embedding_text_sha256" in message
    assert f"{chunk.document_key}#{chunk.ordinal}" in message
    assert str(chunk.chunk_version_id) in message


def test_snapshot_rejects_wrong_chunk_id() -> None:
    bundle = small_bundle()
    chunk = bundle.chunks[1]
    wrong = _replace_chunk(bundle, 1, chunk_version_id=uuid.uuid4())

    with pytest.raises(CorpusImportError) as caught:
        build_snapshot(wrong)

    message = str(caught.value)
    assert "chunk_version_id" in message
    assert f"{chunk.document_key}#{chunk.ordinal}" in message


def test_snapshot_lists_at_most_ten_offending_chunks() -> None:
    bundle = small_bundle()
    many = [
        _hand_made_chunk(ordinal).model_copy(update={"chunk_version_id": uuid.uuid4()})
        for ordinal in range(100, 112)
    ]
    broken = bundle.model_copy(update={"chunks": [*bundle.chunks, *many]})

    with pytest.raises(CorpusImportError) as caught:
        build_snapshot(broken)

    message = str(caught.value)
    assert "12 chunks" in message
    assert f"{PARACETAMOL}#109" in message
    assert f"{PARACETAMOL}#110" not in message


def _rehashed(chunk: ChunkRecord, **changes: object) -> ChunkRecord:
    """`chunk` with `changes` and a hash and id that match its texts, but not its fields."""
    edited = chunk.model_copy(update=changes)
    document_id = document_id_for(collection_id_for("formulary"), edited.document_key)
    return edited.model_copy(
        update={
            "embedding_text_sha256": sha256_hex(edited.embedding_text),
            "chunk_version_id": chunk_version_id(
                document_id,
                edited.section_keys,
                edited.chunk_text,
                edited.embedding_text,
                CHUNKER_VERSION,
            ),
        }
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"term_annotations": [TermAnnotation(term="INR", vi=["chèn thêm"])]},
        {"context_header": "Paracetamol > Tiêu đề sửa tay"},
        {"colloquial": ColloquialMapping(key="x", aliases=["tên chèn thêm"])},
    ],
    ids=["term_annotations", "context_header", "colloquial"],
)
def test_snapshot_rejects_fields_the_embedding_text_was_not_composed_from(
    changes: dict[str, object],
) -> None:
    bundle = small_bundle()
    chunk = bundle.chunks[0]
    edited = bundle.model_copy(
        update={"chunks": [_rehashed(chunk, **changes), *bundle.chunks[1:]]}
    )

    with pytest.raises(CorpusImportError) as caught:
        build_snapshot(edited)

    message = str(caught.value)
    assert f"{chunk.document_key}#{chunk.ordinal} ({chunk.chunk_version_id})" in message
    assert "embedding_text does not match its context header" in message
    assert "sha256" not in message and "chunk_version_id is not" not in message


def test_snapshot_refuses_a_plain_research_bundle() -> None:
    bundle = small_bundle()
    manifest = bundle.manifest.model_copy(
        update={"chunker_version": f"{CHUNKER_VERSION}+plain"}
    )
    plain = bundle.model_copy(
        update={
            "manifest": manifest,
            "chunks": [
                _rehashed(chunk, embedding_text=chunk.chunk_text)
                for chunk in bundle.chunks
            ],
        }
    )

    with pytest.raises(CorpusImportError) as caught:
        build_snapshot(plain)

    message = str(caught.value)
    assert "chunker-v2+plain is a research-only variant" in message
    assert "production does not import" in message
