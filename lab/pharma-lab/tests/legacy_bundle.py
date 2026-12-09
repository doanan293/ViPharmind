"""A knowledge-bundle/v1 directory (sections, no chunks) for tests of the tooling that
still reads sections, until the real bundles are exported again as v2."""

from pathlib import Path

from pharma_lab.bundle.contract import LEGACY_SCHEMA_VERSION, KnowledgeBundle
from pharma_lab.bundle.export import ExportRequest, export_bundle
from pharma_lab.bundle.files import read_bundle, write_bundle

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "rag_final_small"


def export_legacy_bundle(output_dir: Path) -> Path:
    """Export the small rag-final fixture as a v1 bundle at `output_dir`."""
    scratch = output_dir.with_name(f"{output_dir.name}.v2")
    result = export_bundle(
        ExportRequest(
            rag_final_dir=FIXTURE,
            glossary_path=FIXTURE / "term_glossary.json",
            mappings_path=FIXTURE / "colloquial_mappings.json",
            output_dir=scratch,
        )
    )
    v2 = read_bundle(scratch)
    manifest = v2.manifest.model_copy(
        update={
            "schema_version": LEGACY_SCHEMA_VERSION,
            "chunker_version": None,
            "chunk_count": 0,
            "files": {},
        }
    )
    legacy = KnowledgeBundle(
        manifest=manifest,
        documents=v2.documents,
        sections=list(result.sections),
        glossary=v2.glossary,
        colloquial_mappings=v2.colloquial_mappings,
    )
    write_bundle(legacy, output_dir)
    return output_dir
