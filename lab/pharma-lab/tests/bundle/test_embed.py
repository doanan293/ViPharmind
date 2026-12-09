import json
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from openai import AsyncOpenAI

from pharma_lab.bundle.chunks import iter_document_chunks
from pharma_lab.bundle.contract import (
    BundleEmbeddingFile,
    KnowledgeBundle,
    model_slug,
)
from pharma_lab.bundle.embed import (
    BundleEmbedRequest,
    collect_embedding_inputs,
    embed_bundle,
)
from pharma_lab.bundle.export import ExportRequest, export_bundle
from pharma_lab.bundle.files import (
    read_bundle,
    read_bundle_embeddings,
)
from pharma_lab.models.embedding.service import (
    OPENROUTER_BATCH_SIZE,
    OpenRouterTextEmbeddingBackend,
    TextEmbeddingRequest,
    TextEmbeddingResult,
    open_text_cache,
    openrouter_api_key,
)
from pharma_lab.models.embedding.text_embeddings import (
    EmbeddingInput,
    TextEmbeddingError,
    read_embedding_inputs,
    text_sha256,
    write_embedding_inputs,
)
from pharma_lab.models.runtime.catalog import require_model

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "rag_final_small"
MODEL = "qwen3-embedding:4b-q8_0"
OTHER_MODEL = "embeddinggemma:300m-q8_0"
DIMS = require_model(MODEL).vector_dimension or 0


def fake_vector(text: str, dims: int = DIMS) -> list[float]:
    return [float(len(text) % 7)] * dims


class CacheFillingBackend:
    def __init__(self, *, incomplete: bool = False, skip: int = 0) -> None:
        self.incomplete = incomplete
        self.skip = skip
        self.requests: list[TextEmbeddingRequest] = []

    def run(self, request: TextEmbeddingRequest) -> TextEmbeddingResult:
        self.requests.append(request)
        if self.incomplete:
            return TextEmbeddingResult(None, ("profile=pending",), incomplete=True)
        dims = require_model(request.model).vector_dimension or 0
        cache = open_text_cache(request.cache_path, request.model)
        for item in read_embedding_inputs(request.inputs_path)[self.skip :]:
            if cache.get(item.embedding_text_sha256) is None:
                cache.set(
                    item.embedding_text_sha256, fake_vector(item.embedding_text, dims)
                )
        return TextEmbeddingResult(request.cache_path, ("fake",))


def _bundle_dir(tmp_path: Path) -> Path:
    export_bundle(
        ExportRequest(
            rag_final_dir=FIXTURE,
            glossary_path=FIXTURE / "term_glossary.json",
            mappings_path=FIXTURE / "colloquial_mappings.json",
            output_dir=tmp_path / "bundle",
        )
    )
    return tmp_path / "bundle"


def _request(
    tmp_path: Path, bundle_dir: Path, model: str = MODEL
) -> BundleEmbedRequest:
    return BundleEmbedRequest(
        bundle_dir=bundle_dir,
        model=model,
        cache_path=tmp_path / f"{model_slug(model)}.jsonl",
        work_dir=tmp_path / "work",
    )


def test_collect_embedding_inputs_is_unique_and_hashed(tmp_path: Path) -> None:
    bundle: KnowledgeBundle = read_bundle(_bundle_dir(tmp_path))

    inputs = collect_embedding_inputs(bundle)

    assert len(inputs) == len(
        {
            d.embedding_text_sha256
            for item in iter_document_chunks(bundle)
            for d in item.drafts
        }
    )
    assert len(inputs) >= 2
    assert [item.embedding_text_sha256 for item in inputs] == sorted(
        item.embedding_text_sha256 for item in inputs
    )
    assert all(
        item.embedding_text_sha256 == text_sha256(item.embedding_text)
        for item in inputs
    )


def test_embed_bundle_writes_embeddings_file_and_manifest(tmp_path: Path) -> None:
    bundle_dir = _bundle_dir(tmp_path)
    backend = CacheFillingBackend()

    result = embed_bundle(_request(tmp_path, bundle_dir), backend)

    assert not result.incomplete
    expected = len(collect_embedding_inputs(read_bundle(bundle_dir)))
    assert (result.inputs, result.vectors) == (expected, expected)
    expected_file = f"embeddings/{model_slug(MODEL)}.jsonl"
    assert result.embeddings_file == expected_file
    assert (bundle_dir / expected_file).is_file()
    assert result.manifest is not None
    assert result.manifest.embeddings == [
        BundleEmbeddingFile(model=MODEL, dims=DIMS, file=expected_file)
    ]
    reloaded = read_bundle(bundle_dir)
    assert reloaded.manifest == result.manifest
    vectors = read_bundle_embeddings(bundle_dir, reloaded.manifest, MODEL, DIMS)
    assert vectors == {
        item.embedding_text_sha256: fake_vector(item.embedding_text)
        for item in collect_embedding_inputs(reloaded)
    }
    assert backend.requests[0].inputs_path == (
        tmp_path / "work" / require_model(MODEL).slug / "embedding_inputs.jsonl"
    )


def test_embedding_another_model_leaves_existing_embedding_files_untouched(
    tmp_path: Path,
) -> None:
    bundle_dir = _bundle_dir(tmp_path)
    embed_bundle(_request(tmp_path, bundle_dir), CacheFillingBackend())
    first_file = bundle_dir / f"embeddings/{model_slug(MODEL)}.jsonl"
    before = (first_file.read_bytes(), first_file.stat().st_mtime_ns)

    result = embed_bundle(
        _request(tmp_path, bundle_dir, OTHER_MODEL), CacheFillingBackend()
    )

    assert result.manifest is not None
    assert [entry.model for entry in result.manifest.embeddings] == [
        OTHER_MODEL,
        MODEL,
    ]
    assert (first_file.read_bytes(), first_file.stat().st_mtime_ns) == before
    assert read_bundle(bundle_dir).manifest == result.manifest


def test_incomplete_embedding_leaves_the_bundle_untouched(tmp_path: Path) -> None:
    bundle_dir = _bundle_dir(tmp_path)

    result = embed_bundle(
        _request(tmp_path, bundle_dir), CacheFillingBackend(incomplete=True)
    )

    assert result.incomplete
    assert result.manifest is None
    assert not (bundle_dir / "embeddings").exists()
    assert read_bundle(bundle_dir).manifest.embeddings == []


def test_a_vector_missing_from_the_cache_fails_without_touching_the_bundle(
    tmp_path: Path,
) -> None:
    bundle_dir = _bundle_dir(tmp_path)
    before = {path.name: path.read_bytes() for path in bundle_dir.iterdir()}

    with pytest.raises(TextEmbeddingError, match="is missing"):
        embed_bundle(_request(tmp_path, bundle_dir), CacheFillingBackend(skip=1))

    assert {path.name: path.read_bytes() for path in bundle_dir.iterdir()} == before


BACKEND_FIXTURE = (
    Path(__file__).resolve().parents[4]
    / "services"
    / "backend"
    / "tests"
    / "fixtures"
    / "knowledge_bundle_small"
)


def test_shared_backend_fixture_bundle_is_read_and_fully_embedded() -> None:
    bundle = read_bundle(BACKEND_FIXTURE)

    inputs = collect_embedding_inputs(bundle)

    assert inputs
    vectors = read_bundle_embeddings(
        BACKEND_FIXTURE, bundle.manifest, "fake-embedding-4d", 4
    )
    assert {item.embedding_text_sha256 for item in inputs} <= set(vectors)


REMOTE_MODEL = "qwen/qwen3-embedding-8b"
REMOTE_DIMS = 4


class FakeOpenRouter:
    """An OpenAI-compatible embeddings endpoint behind an in-memory transport."""

    def __init__(self, dims: int = REMOTE_DIMS) -> None:
        self.dims = dims
        self.requests: list[list[str]] = []
        self.client = AsyncOpenAI(
            api_key="test-key",
            base_url="https://fake.invalid/v1",
            max_retries=0,
            http_client=httpx2.AsyncClient(
                transport=httpx2.MockTransport(self._handle)
            ),
        )

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        texts: list[str] = body["input"]
        assert body["model"] == REMOTE_MODEL
        self.requests.append(texts)
        # Answer out of order to prove the caller sorts by index.
        data = [
            {
                "object": "embedding",
                "index": index,
                "embedding": [float(len(text) % 7)] * self.dims,
            }
            for index, text in enumerate(texts)
        ]
        return httpx2.Response(
            200,
            json={
                "object": "list",
                "model": REMOTE_MODEL,
                "data": list(reversed(data)),
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            },
        )


def _remote_request(tmp_path: Path, bundle_dir: Path) -> BundleEmbedRequest:
    return BundleEmbedRequest(
        bundle_dir=bundle_dir,
        model=REMOTE_MODEL,
        dimension=REMOTE_DIMS,
        cache_path=tmp_path / "remote-cache.jsonl",
        work_dir=tmp_path / "work",
    )


def test_openrouter_embed_only_calls_for_uncached_texts(tmp_path: Path) -> None:
    bundle_dir = _bundle_dir(tmp_path)
    fake = FakeOpenRouter()
    backend = OpenRouterTextEmbeddingBackend(fake.client)

    first = embed_bundle(_remote_request(tmp_path, bundle_dir), backend)
    calls_after_first = len(fake.requests)
    second = embed_bundle(_remote_request(tmp_path, bundle_dir), backend)

    expected = len(collect_embedding_inputs(read_bundle(bundle_dir)))
    assert not first.incomplete
    assert sum(len(batch) for batch in fake.requests) == expected
    assert all(len(batch) <= OPENROUTER_BATCH_SIZE for batch in fake.requests)
    assert calls_after_first >= 1
    assert len(fake.requests) == calls_after_first  # the second run made 0 calls
    assert second.vectors == expected
    expected_file = "embeddings/qwen_qwen3_embedding_8b.jsonl"
    assert first.embeddings_file == expected_file
    reloaded = read_bundle(bundle_dir)
    assert reloaded.manifest.embeddings == [
        BundleEmbeddingFile(model=REMOTE_MODEL, dims=REMOTE_DIMS, file=expected_file)
    ]
    vectors = read_bundle_embeddings(
        bundle_dir, reloaded.manifest, REMOTE_MODEL, REMOTE_DIMS
    )
    assert vectors == {
        item.embedding_text_sha256: fake_vector(item.embedding_text, REMOTE_DIMS)
        for item in collect_embedding_inputs(reloaded)
    }


def test_openrouter_embed_sends_batches_of_32(tmp_path: Path) -> None:
    fake = FakeOpenRouter()
    texts = [EmbeddingInput(text_sha256(f"t{i}"), f"t{i}") for i in range(70)]
    inputs_path = tmp_path / "inputs.jsonl"
    write_embedding_inputs(texts, inputs_path)

    OpenRouterTextEmbeddingBackend(fake.client).run(
        TextEmbeddingRequest(
            inputs_path=inputs_path,
            model=REMOTE_MODEL,
            cache_path=tmp_path / "cache.jsonl",
            force=False,
            dry_run=False,
            budget_seconds=1,
            request_timeout_seconds=1,
            dimension=REMOTE_DIMS,
        )
    )

    assert sorted(len(batch) for batch in fake.requests) == [6, 32, 32]


def test_openrouter_embed_rejects_wrong_dimension(tmp_path: Path) -> None:
    bundle_dir = _bundle_dir(tmp_path)
    fake = FakeOpenRouter(dims=REMOTE_DIMS - 1)

    with pytest.raises(TextEmbeddingError, match="3-dimension vector, expected 4"):
        embed_bundle(
            _remote_request(tmp_path, bundle_dir),
            OpenRouterTextEmbeddingBackend(fake.client),
        )

    assert read_bundle(bundle_dir).manifest.embeddings == []
    assert (
        not (tmp_path / "remote-cache.jsonl").exists()
        or not (
            open_text_cache(tmp_path / "remote-cache.jsonl", REMOTE_MODEL, REMOTE_DIMS)
        ).digests()
    )


def test_openrouter_dry_run_makes_no_call(tmp_path: Path) -> None:
    fake = FakeOpenRouter()

    result = embed_bundle(
        replace(_remote_request(tmp_path, _bundle_dir(tmp_path)), dry_run=True),
        OpenRouterTextEmbeddingBackend(fake.client),
    )

    assert result.manifest is None
    assert fake.requests == []


def test_openrouter_key_comes_from_the_environment_or_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("OPENROUTER_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert openrouter_api_key(env_file) == "from-file"

    monkeypatch.setenv("OPENROUTER_API_KEY", "from-process")
    assert openrouter_api_key(env_file) == "from-process"

    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(TextEmbeddingError, match="OPENROUTER_API_KEY"):
        openrouter_api_key(tmp_path / "missing.env")
