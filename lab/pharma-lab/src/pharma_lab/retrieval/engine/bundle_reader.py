"""The corpus reader of the lab: chunk text comes from the bundle, not from Postgres.

It replaces the backend's `PostgresCorpusReader`. The backend chunks a bundle when it
imports it and reads the chunks back from Postgres; the lab chunks the bundle in memory
with the same chunker, so one bundle is one release whose id derives from its digest.
"""

import uuid
from collections.abc import Sequence

from pharma_lab.bundle.chunker import (
    ChunkDraft,
    canonical_json,
    chunk_document,
    collection_id_for,
    document_id_for,
    sha256_hex,
)
from pharma_lab.bundle.contract import KnowledgeBundle, SectionRecord
from pharma_lab.common.identity import release_id_for_bundle
from pharma_lab.retrieval.engine.models import (
    ChunkRecord,
    ColloquialMapping,
    TermAnnotation,
)
from pharma_lab.retrieval.engine.ports import ChunkKey


def bundle_digest(bundle: KnowledgeBundle) -> str:
    """Sha256 of the knowledge content and its chunking, as the backend computes it.

    The rest of the manifest and precomputed vectors are excluded.
    """
    content = {
        "documents": [record.model_dump(mode="json") for record in bundle.documents],
        "sections": [record.model_dump(mode="json") for record in bundle.sections],
        "glossary": [entry.model_dump(mode="json") for entry in bundle.glossary],
        "colloquial_mappings": [
            mapping.model_dump(mode="json") for mapping in bundle.colloquial_mappings
        ],
        # Chunking decides the chunks, so a bundle rechunked is another release.
        "chunking": bundle.manifest.chunking.model_dump(mode="json"),
    }
    return sha256_hex(canonical_json(content))


def bundle_chunks(bundle: KnowledgeBundle) -> list[ChunkDraft]:
    """Every chunk of `bundle`, document by document in the order the backend imports.

    Raises:
        ValueError: When a section names a document the bundle does not have.
    """
    records = {record.key: record for record in bundle.documents}
    collection_id = collection_id_for(bundle.manifest.collection.key)
    chunking = bundle.manifest.chunking
    sections_by_document: dict[str, list[SectionRecord]] = {}
    for section in bundle.sections:
        if section.document_key not in records:
            raise ValueError(
                f"section {section.key} references unknown document "
                f"{section.document_key}"
            )
        sections_by_document.setdefault(section.document_key, []).append(section)
    return [
        draft
        for document_key, members in sections_by_document.items()
        for draft in chunk_document(
            document_id_for(collection_id, document_key),
            records[document_key],
            members,
            bundle.glossary,
            bundle.colloquial_mappings,
            target_chars=chunking.target_chars,
            max_chars=chunking.max_chars,
            enrichment=chunking.enrichment,
        )
    ]


class BundleCorpusReader:
    """CorpusReader over one knowledge bundle, chunked once in memory."""

    def __init__(self, bundle: KnowledgeBundle) -> None:
        """Chunk `bundle`; its collection's current release is the bundle's release."""
        self._collection_key = bundle.manifest.collection.key
        self.collection_id = collection_id_for(self._collection_key)
        self.release_id = release_id_for_bundle(bundle_digest(bundle))
        documents = {record.key: record for record in bundle.documents}
        self._records: dict[ChunkKey, ChunkRecord] = {}
        for draft in bundle_chunks(bundle):
            document = documents[draft.document_key]
            self._records[(self.release_id, draft.chunk_version_id)] = ChunkRecord(
                chunk_version_id=draft.chunk_version_id,
                release_id=self.release_id,
                collection_id=self.collection_id,
                document_key=draft.document_key,
                ordinal=draft.ordinal,
                section_keys=list(draft.section_keys),
                headings=list(draft.headings),
                source=document.source.title,
                title=document.title,
                start_page=draft.start_page,
                end_page=draft.end_page,
                context_header=draft.context_header,
                chunk_text=draft.chunk_text,
                embedding_text=draft.embedding_text,
                colloquial_mapping=None
                if draft.colloquial is None
                else ColloquialMapping.model_validate(draft.colloquial.model_dump()),
                term_annotations=[
                    TermAnnotation.model_validate(term.model_dump())
                    for term in draft.term_annotations
                ],
            )

    async def current_releases(
        self, collection_keys: Sequence[str]
    ) -> dict[uuid.UUID, uuid.UUID]:
        """{collection_id: release_id} of the bundle when its key is in `collection_keys`."""
        if self._collection_key not in collection_keys:
            return {}
        return {self.collection_id: self.release_id}

    async def load_chunks(self, keys: Sequence[ChunkKey]) -> list[ChunkRecord]:
        """The chunk records for `keys` that the bundle has, in the order of `keys`."""
        return [self._records[key] for key in keys if key in self._records]
