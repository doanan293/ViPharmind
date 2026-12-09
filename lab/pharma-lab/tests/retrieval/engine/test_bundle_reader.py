import uuid
from pathlib import Path

from pharma_lab.bundle.chunker import collection_id_for
from pharma_lab.bundle.files import read_bundle
from pharma_lab.common.identity import release_id_for_bundle
from pharma_lab.retrieval.engine.bundle_reader import (
    BundleCorpusReader,
    bundle_chunks,
    bundle_digest,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
BUNDLE = FIXTURES / "bundles" / "formulary-sample"


async def test_bundle_reader_returns_chunks_for_known_keys() -> None:
    bundle = read_bundle(BUNDLE)
    reader = BundleCorpusReader(bundle)
    release = release_id_for_bundle(bundle_digest(bundle))
    drafts = bundle_chunks(bundle)
    wanted = drafts[:3]
    unknown = (release, uuid.uuid4())
    other_release = (uuid.uuid4(), wanted[0].chunk_version_id)

    records = await reader.load_chunks(
        [*[(release, d.chunk_version_id) for d in wanted], unknown, other_release]
    )

    by_id = {record.chunk_version_id: record for record in records}
    assert set(by_id) == {d.chunk_version_id for d in wanted}
    for draft in wanted:
        record = by_id[draft.chunk_version_id]
        assert record.release_id == release
        assert record.collection_id == collection_id_for("formulary")
        assert (record.document_key, record.ordinal) == (
            draft.document_key,
            draft.ordinal,
        )
        assert record.section_keys == draft.section_keys
        assert record.embedding_text == draft.embedding_text
        assert record.chunk_text == draft.chunk_text
        document = next(d for d in bundle.documents if d.key == draft.document_key)
        assert (record.title, record.source) == (document.title, document.source.title)


async def test_bundle_reader_has_one_current_release_for_its_collection() -> None:
    bundle = read_bundle(BUNDLE)
    reader = BundleCorpusReader(bundle)

    assert await reader.current_releases(["formulary", "other"]) == {
        collection_id_for("formulary"): release_id_for_bundle(bundle_digest(bundle))
    }
    assert await reader.current_releases(["other"]) == {}


def test_release_id_is_stable_and_differs_per_digest() -> None:
    assert release_id_for_bundle("a" * 64) == release_id_for_bundle("a" * 64)
    assert release_id_for_bundle("a" * 64) != release_id_for_bundle("b" * 64)
    assert (
        release_id_for_bundle("a" * 64).version
        == uuid.uuid5(uuid.NAMESPACE_URL, "x").version
    )


def test_bundle_digest_ignores_the_manifest_but_follows_the_chunking() -> None:
    bundle = read_bundle(BUNDLE)
    renamed = bundle.model_copy(
        update={
            "manifest": bundle.manifest.model_copy(
                update={"document_count": bundle.manifest.document_count + 1}
            )
        }
    )
    rechunked = bundle.model_copy(
        update={
            "manifest": bundle.manifest.model_copy(
                update={
                    "chunking": bundle.manifest.chunking.model_copy(
                        update={"target_chars": 1}
                    )
                }
            )
        }
    )

    assert bundle_digest(renamed) == bundle_digest(bundle)
    assert bundle_digest(rechunked) != bundle_digest(bundle)
