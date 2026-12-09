"""The small knowledge bundle (``knowledge-bundle/v2``) shared by the backend tests.

`small_sections()`, `build_small_bundle()` and `build_small_embeddings()` are the source of
truth: the sections are chunked by the backend chunker, as pharma-lab chunks the real
corpus. After changing them, or after the chunker or enrichment changes, regenerate the
committed copy with `uv run python -m tests.corpus_fixtures`;
`tests/test_corpus_fixtures.py` fails while the committed copy is stale.
"""

import shutil
from pathlib import Path

from pharma_agent.domain.corpus.authoring import chunk_sections
from pharma_agent.domain.corpus.bundle import (
    BlockKind,
    BlockRecord,
    BundleCollection,
    BundleGenerator,
    BundleManifest,
    ChunkRecord,
    ColloquialMappingRecord,
    DocumentKind,
    DocumentRecord,
    GlossaryEntry,
    KnowledgeBundle,
    SectionRecord,
    SourceInfo,
)
from pharma_agent.domain.corpus.chunking import CHUNKER_VERSION
from pharma_agent.domain.corpus.enrichment import compose_embedding_text
from pharma_agent.domain.corpus.identity import chunk_version_id, sha256_hex
from pharma_agent.domain.corpus.models import (
    CorpusSnapshot,
    collection_id_for,
    document_id_for,
)
from pharma_agent.infra.corpus.bundle_files import (
    read_bundle,
    read_bundle_embeddings,
    write_bundle,
    write_bundle_embeddings,
)
from tests.fakes import FAKE_EMBEDDING_MODEL, fake_vector

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "knowledge_bundle_small"
COLLECTION_KEY = "formulary"
COLLECTION_TITLE = "Dược thư Quốc gia Việt Nam (fixture)"

PARACETAMOL = "drug:paracetamol"
LEAFLET = "leaflet:thuoc-giam-dau:panadol-extra"
DOSAGE_SECTION = "drug:paracetamol:lieu-luong-va-cach-dung"
PHARMACOLOGY_SECTION = "drug:paracetamol:duoc-ly-va-co-che-tac-dung"
INTERACTIONS_SECTION = "drug:paracetamol:tuong-tac-thuoc"
BRANDS_SECTION = "drug:paracetamol:biet-duoc"
LEAFLET_SECTION = "leaflet:thuoc-giam-dau:panadol-extra:cong-dung"

FORMULARY_SOURCE = SourceInfo(title="Dược thư Quốc gia Việt Nam 2022", url=None)

INTERACTIONS_TABLE = """| Thuốc phối hợp | Tương tác | Xử trí |
| --- | --- | --- |
| Warfarin | Tăng tác dụng chống đông khi dùng paracetamol liều cao kéo dài | Theo dõi INR |
| Rượu | Tăng nguy cơ độc tính trên gan | Tránh uống rượu |
| NSAID | Tăng nguy cơ tác dụng phụ trên thận khi phối hợp lâu dài | Hạn chế phối hợp kéo dài |"""

BRAND_INDEX = """Efferalgan (UPSA) - viên sủi 500 mg
Hapacol (DHG Pharma) - gói bột 250 mg
Panadol (GSK) - viên nén 500 mg
Tylenol (Johnson & Johnson) - viên nén 325 mg"""


def _pharmacology_paragraphs(first: int, count: int) -> str:
    return "\n\n".join(
        " ".join(
            f"Đoạn {paragraph}, ý {sentence}: paracetamol ức chế tổng hợp prostaglandin "
            "ở hệ thần kinh trung ương nên hạ sốt và giảm đau, còn tác dụng chống viêm "
            "ngoại vi rất yếu."
            for sentence in range(1, 7)
        )
        for paragraph in range(first, first + count)
    )


def _documents() -> list[DocumentRecord]:
    return [
        DocumentRecord(
            key=PARACETAMOL,
            kind=DocumentKind.DRUG_MONOGRAPH,
            title="Paracetamol",
            source=FORMULARY_SOURCE,
            attributes={"atc": "N02BE01"},
        ),
        DocumentRecord(
            key=LEAFLET,
            kind=DocumentKind.LEAFLET,
            title="Panadol Extra",
            source=SourceInfo(title="Tờ hướng dẫn sử dụng", url=None),
            attributes={"category": "thuoc-giam-dau"},
        ),
    ]


def small_sections() -> list[SectionRecord]:
    """The sections the fixture's chunks are made from."""
    return [
        SectionRecord(
            key=DOSAGE_SECTION,
            document_key=PARACETAMOL,
            heading="Liều lượng và cách dùng",
            context_path=["Liều lượng và cách dùng"],
            ordinal=1,
            start_page=120,
            end_page=120,
            blocks=[
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown="Người lớn: uống 500 mg đến 1 g mỗi 4 đến 6 giờ khi cần, "
                    "tối đa 4 g mỗi ngày.",
                    start_page=120,
                    end_page=120,
                ),
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown="Trẻ em: 10 đến 15 mg/kg mỗi 4 đến 6 giờ, không quá 5 lần "
                    "trong 24 giờ. Người suy gan cần giảm liều.",
                    start_page=120,
                    end_page=120,
                ),
            ],
        ),
        SectionRecord(
            key=PHARMACOLOGY_SECTION,
            document_key=PARACETAMOL,
            heading="Dược lý và cơ chế tác dụng",
            context_path=["Dược lý và cơ chế tác dụng"],
            ordinal=2,
            start_page=121,
            end_page=124,
            blocks=[
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown=_pharmacology_paragraphs(1, 5),
                    start_page=121,
                    end_page=121,
                ),
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown=_pharmacology_paragraphs(6, 5),
                    start_page=122,
                    end_page=122,
                ),
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown=_pharmacology_paragraphs(11, 5),
                    start_page=123,
                    end_page=123,
                ),
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown=_pharmacology_paragraphs(16, 5)
                    + "\n\nNgười thiếu G6PD dùng liều điều trị thường dung nạp tốt; "
                    "quá liều gây hoại tử tế bào gan do tích lũy "
                    "N-acetyl-p-benzoquinon imin.",
                    start_page=124,
                    end_page=124,
                ),
            ],
        ),
        SectionRecord(
            key=INTERACTIONS_SECTION,
            document_key=PARACETAMOL,
            heading="Tương tác thuốc",
            context_path=["Tương tác thuốc"],
            ordinal=3,
            start_page=125,
            end_page=125,
            blocks=[
                BlockRecord(
                    kind=BlockKind.TABLE,
                    markdown=INTERACTIONS_TABLE,
                    start_page=125,
                    end_page=125,
                    table_key="paracetamol-tuong-tac-thuoc",
                )
            ],
        ),
        SectionRecord(
            key=BRANDS_SECTION,
            document_key=PARACETAMOL,
            heading="Biệt dược",
            context_path=["Biệt dược"],
            ordinal=4,
            start_page=126,
            end_page=126,
            blocks=[
                BlockRecord(
                    kind=BlockKind.INDEX_ENTRIES,
                    markdown=BRAND_INDEX,
                    start_page=126,
                    end_page=126,
                )
            ],
        ),
        SectionRecord(
            key=LEAFLET_SECTION,
            document_key=LEAFLET,
            heading="Công dụng",
            context_path=["Công dụng"],
            ordinal=1,
            blocks=[
                BlockRecord(
                    kind=BlockKind.PROSE,
                    markdown="Panadol Extra chứa paracetamol 500 mg và cafein 65 mg, "
                    "dùng giảm đau đầu, đau răng, đau bụng kinh và hạ sốt.",
                )
            ],
        ),
    ]


def _glossary() -> list[GlossaryEntry]:
    return [
        GlossaryEntry(
            term="NSAID",
            case_sensitive=True,
            vietnamese_expansions=["thuốc chống viêm không steroid"],
            english_expansions=["non-steroidal anti-inflammatory drug"],
            category="drug_class",
            confidence="high",
            source="fixture",
        ),
        GlossaryEntry(
            term="G6PD",
            case_sensitive=True,
            vietnamese_expansions=["glucose-6-phosphat dehydrogenase"],
            english_expansions=["glucose-6-phosphate dehydrogenase"],
            category="enzyme",
            confidence="high",
            source="fixture",
        ),
    ]


def _colloquial_mappings() -> list[ColloquialMappingRecord]:
    return [
        ColloquialMappingRecord(
            key="panadol-extra",
            aliases=["panadol đỏ", "thuốc giảm đau viên đỏ"],
            visual_sign="viên nén dài bao phim màu đỏ",
            product_names=["Panadol Extra"],
            section_keys=[LEAFLET_SECTION],
        )
    ]


def build_small_bundle() -> KnowledgeBundle:
    documents = _documents()
    manifest = BundleManifest(
        schema_version="knowledge-bundle/v2",
        collection=BundleCollection(key=COLLECTION_KEY, title=COLLECTION_TITLE),
        generator=BundleGenerator(
            name="pharma-agent-tests", version="1", build_id="knowledge-bundle-small"
        ),
        source_digests={
            "source_pdf_sha256": sha256_hex("fixture source pdf"),
            "leaflet_source_manifest_sha256": sha256_hex("fixture leaflet source"),
        },
        document_count=len(documents),
        chunk_count=0,
        chunker_version=CHUNKER_VERSION,
        files={},
    )
    bundle = KnowledgeBundle(
        manifest=manifest,
        documents=documents,
        chunks=[],
        glossary=_glossary(),
        colloquial_mappings=_colloquial_mappings(),
    )
    return with_sections(bundle, small_sections())


def with_sections(
    bundle: KnowledgeBundle, sections: list[SectionRecord]
) -> KnowledgeBundle:
    """Copy of `bundle` whose chunks are `sections` chunked by the backend chunker."""
    chunks = chunk_sections(
        bundle.manifest.collection.key,
        bundle.documents,
        sections,
        bundle.glossary,
        bundle.colloquial_mappings,
    )
    manifest = bundle.manifest.model_copy(update={"chunk_count": len(chunks)})
    return bundle.model_copy(update={"manifest": manifest, "chunks": chunks})


def build_small_embeddings(bundle: KnowledgeBundle) -> dict[str, list[float]]:
    """Fake vectors for every chunk of `bundle`, keyed by embedding_text_sha256."""
    return {
        chunk.embedding_text_sha256: fake_vector(chunk.embedding_text)
        for chunk in bundle.chunks
    }


def reidentified(
    chunk: ChunkRecord, collection_key: str, **changes: object
) -> ChunkRecord:
    """`chunk` with `changes`; its embedding text, hash and id follow the content."""
    edited = chunk.model_copy(update=changes)
    edited = edited.model_copy(
        update={
            "embedding_text": compose_embedding_text(
                context_header=edited.context_header,
                chunk_text=edited.chunk_text,
                colloquial=edited.colloquial,
                terms=edited.term_annotations,
            )
        }
    )
    return edited.model_copy(
        update={
            "embedding_text_sha256": sha256_hex(edited.embedding_text),
            "chunk_version_id": chunk_version_id(
                document_id_for(collection_id_for(collection_key), edited.document_key),
                edited.section_keys,
                edited.chunk_text,
                edited.embedding_text,
                CHUNKER_VERSION,
            ),
        }
    )


def write_small_bundle(directory: Path) -> None:
    bundle = build_small_bundle()
    write_bundle(bundle, directory)
    write_bundle_embeddings(
        directory, FAKE_EMBEDDING_MODEL, sorted(build_small_embeddings(bundle).items())
    )


def small_bundle() -> KnowledgeBundle:
    """The committed fixture, read and validated by P1's `read_bundle`."""
    return read_bundle(FIXTURE_DIR)


def small_bundle_embeddings(model: str, dims: int) -> dict[str, list[float]]:
    """The vectors the committed fixture ships, loaded the way `corpus import` loads them."""
    return read_bundle_embeddings(FIXTURE_DIR, small_bundle().manifest, model, dims)


def no_bundle_embeddings(_model: str, _dims: int) -> dict[str, list[float]]:
    """A bundle that ships no vectors for any model."""
    return {}


def embedding_texts(snapshot: CorpusSnapshot) -> dict[str, str]:
    """Every distinct text the snapshot's chunks embed, keyed by its sha256."""
    return {
        chunk.embedding_text_sha256: chunk.embedding_text for chunk in snapshot.chunks
    }


def in_collection(bundle: KnowledgeBundle, collection_key: str) -> KnowledgeBundle:
    """Copy of `bundle` for another collection; chunk ids are scoped to the collection."""
    collection = bundle.manifest.collection.model_copy(update={"key": collection_key})
    return bundle.model_copy(
        update={
            "manifest": bundle.manifest.model_copy(update={"collection": collection}),
            "chunks": [reidentified(chunk, collection_key) for chunk in bundle.chunks],
        }
    )


def with_section_text(
    bundle: KnowledgeBundle, section_key: str, extra: str
) -> KnowledgeBundle:
    """Copy of `bundle` whose first chunk holding the section ends with `extra`.

    A content change: the chunk's texts, hash and id change, the other chunks stay.
    """
    index = next(
        (
            i
            for i, chunk in enumerate(bundle.chunks)
            if section_key in chunk.section_keys
        ),
        None,
    )
    if index is None:
        raise KeyError(section_key)
    chunks = list(bundle.chunks)
    chunk = chunks[index]
    chunks[index] = reidentified(
        chunk,
        bundle.manifest.collection.key,
        chunk_text=f"{chunk.chunk_text}\n\n{extra}",
    )
    return bundle.model_copy(update={"chunks": chunks})


def regenerate(directory: Path = FIXTURE_DIR) -> None:
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    write_small_bundle(directory)


if __name__ == "__main__":
    regenerate()


def with_renamed_documents(bundle: KnowledgeBundle, suffix: str) -> KnowledgeBundle:
    """Copy of `bundle` whose document keys end with `suffix`; section keys follow them."""
    documents = {
        document.key: f"{document.key}{suffix}" for document in bundle.documents
    }

    def renamed(section_key: str, document_key: str) -> str:
        return documents[document_key] + section_key.removeprefix(document_key)

    sections = {
        key: renamed(key, chunk.document_key)
        for chunk in bundle.chunks
        for key in chunk.section_keys
    }
    collection_key = bundle.manifest.collection.key
    return bundle.model_copy(
        update={
            "documents": [
                document.model_copy(update={"key": documents[document.key]})
                for document in bundle.documents
            ],
            "chunks": [
                reidentified(
                    chunk,
                    collection_key,
                    document_key=documents[chunk.document_key],
                    section_keys=[sections[key] for key in chunk.section_keys],
                )
                for chunk in bundle.chunks
            ],
            "colloquial_mappings": [
                mapping.model_copy(
                    update={
                        "section_keys": [sections[key] for key in mapping.section_keys]
                    }
                )
                for mapping in bundle.colloquial_mappings
            ],
        }
    )
