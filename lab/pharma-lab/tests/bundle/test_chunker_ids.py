"""The lab chunker gives the ids the backend chunker gave.

The ids in ``fixtures/chunk_ids/formulary-sample.json`` were frozen from the backend
chunker. The sample bundle is not a pure subset of the real formulary bundle: mapping keys
are renamed to ``mapping-N`` (gitleaks flags the slugs), ``section_keys`` are trimmed to
the kept sections, and counts and digests are recomputed.
"""

import json
from pathlib import Path

from pharma_lab.bundle.chunker import chunk_document, collection_id_for, document_id_for
from pharma_lab.bundle.files import read_bundle

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_lab_chunker_reproduces_frozen_ids() -> None:
    frozen = json.loads(
        (FIXTURES / "chunk_ids" / "formulary-sample.json").read_text(encoding="utf-8")
    )
    bundle = read_bundle(FIXTURES / "bundles" / "formulary-sample")
    collection_id = collection_id_for(bundle.manifest.collection.key)
    chunking = bundle.manifest.chunking

    actual: dict[str, list[dict[str, str]]] = {}
    for document in bundle.documents:
        sections = [s for s in bundle.sections if s.document_key == document.key]
        drafts = chunk_document(
            document_id_for(collection_id, document.key),
            document,
            sections,
            bundle.glossary,
            bundle.colloquial_mappings,
            target_chars=chunking.target_chars,
            max_chars=chunking.max_chars,
            enrichment=chunking.enrichment,
        )
        actual[document.key] = [
            {
                "chunk_version_id": str(draft.chunk_version_id),
                "embedding_text_sha256": draft.embedding_text_sha256,
            }
            for draft in drafts
        ]

    assert len(frozen) == 50
    assert actual == frozen
