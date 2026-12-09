"""The chunks of a knowledge bundle: read from a v2 file or made from a v1 bundle's sections."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from pharma_lab.bundle.chunker import (
    CHUNKER_VERSION,
    ChunkDraft,
    chunk_document,
    collection_id_for,
    document_id_for,
)
from pharma_lab.bundle.contract import (
    MAX_CHUNK_CHARS,
    TARGET_CHUNK_CHARS,
    BundleChunking,
    BundleError,
    DocumentRecord,
    KnowledgeBundle,
    SectionRecord,
)


@dataclass(frozen=True)
class DocumentChunks:
    document: DocumentRecord
    sections: list[SectionRecord]
    drafts: list[ChunkDraft]


def gold_chunk_label(document_key: str, ordinal: int) -> str:
    """Position label used by evaluation gold sets: the document and the chunk's ordinal."""
    return f"{document_key}:chunk-{ordinal:03d}"


def chunker_version_label(chunking: BundleChunking) -> str:
    """Name of the chunker and the research switches it ran with, for the manifest.

    The default packing is the bare chunker version; ``+t1`` is one chunk per section
    and ``+plain`` an index text without enrichment.
    """
    label = CHUNKER_VERSION
    if chunking.target_chars != TARGET_CHUNK_CHARS:
        label += f"+t{chunking.target_chars}"
    if chunking.max_chars != MAX_CHUNK_CHARS:
        label += f"+m{chunking.max_chars}"
    if not chunking.enrichment:
        label += "+plain"
    return label


def chunk_sections(
    bundle: KnowledgeBundle, chunking: BundleChunking | None = None
) -> list[ChunkDraft]:
    """Chunk the sections of `bundle` with `chunking` (default: the manifest's).

    Raises:
        BundleError: a section names a document the bundle does not have.
    """
    chunking = chunking or bundle.manifest.chunking
    by_document: dict[str, list[SectionRecord]] = defaultdict(list)
    for section in bundle.sections:
        by_document[section.document_key].append(section)
    known = {document.key for document in bundle.documents}
    for key in by_document:
        if key not in known:
            raise BundleError(f"section references unknown document {key}")
    collection_id = collection_id_for(bundle.manifest.collection.key)
    return [
        draft
        for document in bundle.documents
        for draft in chunk_document(
            document_id_for(collection_id, document.key),
            document,
            by_document.get(document.key, []),
            bundle.glossary,
            bundle.colloquial_mappings,
            target_chars=chunking.target_chars,
            max_chars=chunking.max_chars,
            enrichment=chunking.enrichment,
        )
    ]


def bundle_chunks(bundle: KnowledgeBundle) -> list[ChunkDraft]:
    """Every chunk of `bundle`, document by document.

    A v2 bundle carries them; a v1 bundle's are made from its sections, as the backend did.
    """
    if bundle.chunks:
        return list(bundle.chunks)
    return chunk_sections(bundle)


def iter_document_chunks(bundle: KnowledgeBundle) -> Iterator[DocumentChunks]:
    """Chunks of every document, with the document's sections when the bundle has them."""
    sections: dict[str, list[SectionRecord]] = defaultdict(list)
    for section in bundle.sections:
        sections[section.document_key].append(section)
    drafts: dict[str, list[ChunkDraft]] = defaultdict(list)
    for draft in bundle_chunks(bundle):
        drafts[draft.document_key].append(draft)
    for document in bundle.documents:
        yield DocumentChunks(
            document=document,
            sections=sections.get(document.key, []),
            drafts=drafts.get(document.key, []),
        )
