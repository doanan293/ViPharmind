import json
import re
from pathlib import Path

import pytest

from pharma_lab.common.artifacts.bundle import ArtifactBundle
from pharma_lab.common.artifacts.manifest import (
    ArtifactContractError,
    sha256_file,
)
from pharma_lab.retrieval.benchmark.relevance_judgments import (
    judgments_path,
    write_judgments,
)
from pharma_lab.retrieval.rerank.rerank_artifacts import finalize_run_rerank_bundle
from pharma_lab.retrieval.rerank.rerank_score_cache import RerankScoreCache
from pharma_lab.retrieval.runs.metrics_artifacts import (
    MetricsArtifactResult,
    publish_metrics_artifact,
    report_dir,
)
from pharma_lab.retrieval.runs.metrics_service import (
    GOLD_ONLY_JUDGMENTS,
    MetricsRequest,
    run_metrics,
    select_rerank_variants,
)
from pharma_lab.retrieval.runs.run_workspace import (
    RerankVariantRecord,
    RunConflictError,
    RunWorkspace,
    load_run_record,
)
from pharma_lab.retrieval.runs.variant_identity import (
    MetricsArtifactIdentity,
    RerankVariantIdentity,
)

MODEL = "qwen3-reranker:0.6b-q8_0"
SLUG = "qwen3_reranker_0_6b_q8_0"


def register_variant(
    run: Path, candidate_bundle: ArtifactBundle, cache: RerankScoreCache
) -> None:
    record = load_run_record(run / "run.json")
    finalize_run_rerank_bundle(
        workspace=RunWorkspace(run, record.identity, record.origin),
        candidate_bundle=candidate_bundle,
        cache_path=cache.path,
        identity=RerankVariantIdentity.create(
            candidate_bundle.manifest.data_sha256, MODEL
        ),
    )


def metrics_identity(evaluation_sha256: str) -> MetricsArtifactIdentity:
    return MetricsArtifactIdentity.create(
        evaluation_sha256=evaluation_sha256,
        candidate_data_sha256="candidates",
        top_k=1,
    )


def publish_empty(
    root: Path, identity: MetricsArtifactIdentity, *, force: bool = False
) -> MetricsArtifactResult:
    return publish_metrics_artifact(
        root,
        identity,
        {"count": 0, "mrr": 0.0},
        {"eval_group": {}, "difficulty": {}},
        [],
        top_k=1,
        force=force,
    )


def test_report_directories_are_named_after_cutoff_and_model(tmp_path: Path) -> None:
    assert report_dir(tmp_path, top_k=30) == (
        tmp_path / "reports" / "baseline" / "top30"
    )
    assert report_dir(tmp_path, top_k=10, model=MODEL) == (
        tmp_path / "reports" / "rerank" / SLUG / "top10"
    )


def test_metrics_publish_baseline_and_rerank_reports_in_the_run(
    complete_run: Path,
    candidate_bundle: ArtifactBundle,
    complete_rerank_cache: RerankScoreCache,
) -> None:
    register_variant(complete_run, candidate_bundle, complete_rerank_cache)

    result = run_metrics(MetricsRequest(complete_run, top_k=1))

    assert result.baseline.artifact_dir == report_dir(complete_run, top_k=1)
    assert [item.artifact_dir for item in result.reranked] == [
        report_dir(complete_run, top_k=1, model=MODEL)
    ]
    for artifact in (result.baseline, *result.reranked):
        assert {path.name for path in artifact.artifact_dir.iterdir()} == {
            "manifest.json",
            "metrics.jsonl",
            "report.md",
        }
    assert (
        run_metrics(MetricsRequest(complete_run, top_k=1)).baseline == result.baseline
    )
    produced = [
        path.relative_to(complete_run).as_posix() for path in complete_run.rglob("*")
    ]
    assert [path for path in produced if re.search(r"[0-9a-f]{12,}", path)] == []


def test_a_report_for_different_inputs_conflicts_unless_forced(tmp_path: Path) -> None:
    first = publish_empty(tmp_path, metrics_identity("a"))

    with pytest.raises(RunConflictError, match="top1"):
        publish_empty(tmp_path, metrics_identity("b"))
    replaced = publish_empty(tmp_path, metrics_identity("b"), force=True)

    assert replaced.artifact_dir == first.artifact_dir
    assert replaced.metrics_sha256 == metrics_identity("b").sha256


def test_select_variants_returns_all_or_the_named_model() -> None:
    qwen = RerankVariantRecord(MODEL, "a" * 64, f"rerank/{SLUG}")
    bge = RerankVariantRecord(
        "bge-reranker-v2-m3:q8_0", "b" * 64, "rerank/bge_reranker_v2_m3_q8_0"
    )
    variants = {SLUG: qwen, "bge_reranker_v2_m3_q8_0": bge}

    assert list(select_rerank_variants(variants, model=None)) == [
        "bge_reranker_v2_m3_q8_0",
        SLUG,
    ]
    assert select_rerank_variants(variants, model=MODEL) == {SLUG: qwen}
    with pytest.raises(ValueError, match="available: qwen3-reranker"):
        select_rerank_variants({SLUG: qwen}, model="bge-reranker-v2-m3:q8_0")


def test_metrics_leave_reports_of_unregistered_rerankers_alone(complete_run: Path):
    report = (
        complete_run
        / "reports"
        / "rerank"
        / "bge_reranker_v2_gemma_f16"
        / "top1"
        / "report.md"
    )
    report.parent.mkdir(parents=True)
    report.write_text("final Gemma numbers\n", encoding="utf-8")

    result = run_metrics(MetricsRequest(complete_run, top_k=1))

    assert result.reranked == ()
    assert report.read_text(encoding="utf-8") == "final Gemma numbers\n"


def _evaluation_of(run: Path) -> Path:
    return run.parent / "evaluation.jsonl"


def _baseline_identity(run: Path) -> dict:
    manifest = report_dir(run, top_k=1) / "manifest.json"
    return json.loads(manifest.read_text(encoding="utf-8"))["identity"]


def test_metrics_record_the_relevance_judgments_they_scored_with(
    complete_run: Path,
) -> None:
    run_metrics(MetricsRequest(complete_run, top_k=1))

    judgments = judgments_path(_evaluation_of(complete_run))
    assert _baseline_identity(complete_run)["judgments_sha256"] == sha256_file(
        judgments
    )


def test_metrics_score_an_accepted_chunk_as_a_hit(complete_run: Path) -> None:
    evaluation = _evaluation_of(complete_run)
    write_judgments(
        [
            {
                "query_id": "query-1",
                "intents": [
                    {
                        "section_id": "section-1",
                        "intent": "dosage",
                        "accepted_chunk_ids": ["chunk-1"],
                    }
                ],
            }
        ],
        evaluation_path=evaluation,
        output_path=judgments_path(evaluation),
    )

    result = run_metrics(MetricsRequest(complete_run, top_k=1, force=True))

    rows = result.baseline.results_path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(row)["mrr"] for row in rows] == [1.0]


def test_metrics_refuse_a_run_without_relevance_judgments(complete_run: Path) -> None:
    judgments_path(_evaluation_of(complete_run)).unlink()

    with pytest.raises(ArtifactContractError, match="pharma-lab evaluation judgments"):
        run_metrics(MetricsRequest(complete_run, top_k=1))


def test_gold_only_metrics_ignore_judgments_and_report_apart(
    complete_run: Path,
    candidate_bundle: ArtifactBundle,
    complete_rerank_cache: RerankScoreCache,
) -> None:
    """A rechunked run (D7) has other chunk labels than the judgments, so it is scored
    by gold sections alone, in its own report next to the judged one."""
    register_variant(complete_run, candidate_bundle, complete_rerank_cache)
    evaluation = _evaluation_of(complete_run)
    write_judgments(
        [
            {
                "query_id": "query-1",
                "intents": [
                    {
                        "section_id": "section-1",
                        "intent": "dosage",
                        "accepted_chunk_ids": ["chunk-1"],
                    }
                ],
            }
        ],
        evaluation_path=evaluation,
        output_path=judgments_path(evaluation),
    )

    judged = run_metrics(MetricsRequest(complete_run, top_k=1, force=True))
    gold = run_metrics(MetricsRequest(complete_run, top_k=1, gold_only=True))

    assert gold.baseline.artifact_dir == report_dir(
        complete_run, top_k=1, gold_only=True
    )
    assert gold.baseline.artifact_dir.name == "top1-gold"
    assert [item.artifact_dir for item in gold.reranked] == [
        report_dir(complete_run, top_k=1, model=MODEL, gold_only=True)
    ]
    assert gold.baseline.artifact_dir != judged.baseline.artifact_dir
    # The judged report is left as it was.
    assert judged.baseline.results_path.is_file()

    def mrr(result) -> list[float]:
        rows = result.baseline.results_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(row)["mrr"] for row in rows]

    assert mrr(judged) == [1.0]
    assert mrr(gold) == [0.0]
    identity = json.loads(
        (gold.baseline.artifact_dir / "manifest.json").read_text(encoding="utf-8")
    )["identity"]
    assert identity["judgments_sha256"] == GOLD_ONLY_JUDGMENTS


def test_gold_only_metrics_need_no_judgments_file(complete_run: Path) -> None:
    judgments_path(_evaluation_of(complete_run)).unlink()

    result = run_metrics(MetricsRequest(complete_run, top_k=1, gold_only=True))

    assert result.baseline.results_path.is_file()
