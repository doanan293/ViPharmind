import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from pharma_lab.common.identity import LegacyRunError
from pharma_lab.e2e.runs.run_identity import RunIdentity, open_run
from pharma_lab.retrieval.runs.run_workspace import load_run_record

TOOL = Path(__file__).resolve().parents[2] / "tools" / "migrate_runs.py"
SPEC = importlib.util.spec_from_file_location("migrate_runs", TOOL)
assert SPEC is not None and SPEC.loader is not None
migrate_runs = importlib.util.module_from_spec(SPEC)
sys.modules["migrate_runs"] = migrate_runs
SPEC.loader.exec_module(migrate_runs)

NEW_RELEASE = "11111111-2222-5333-8444-555555555555"


def _release_of(name: str) -> str:
    return NEW_RELEASE


def _write(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    return text


def _e2e_v1() -> dict[str, Any]:
    return {
        "budget": {"max_llm_calls": 10},
        "config": "full",
        "golden_sha256": "g",
        "pipeline": {"rephrase": True},
        "release_id": "74b91e77-22f7-4d4f-abe5-728967a161c5",
        "rerank": {"model": "m", "protocol": "native_rerank"},
        "retrieval": {
            "hydrate_window": 1,
            "mode": "hybrid",
            "qdrant_collection": "chunks_current",
        },
        "role_models": {"answer": {"model": "x"}},
    }


def _retrieval_v1() -> dict[str, Any]:
    return {
        "schema_version": 3,
        "origin": "backend",
        "candidates_dir": "candidates",
        "rerank_variants": {},
        "identity": {
            "evaluation_path": "evaluation/gold/e.jsonl",
            "evaluation_sha256": "e",
            "collection_name": "eval_q",
            "embedding_model": "m",
            "query_embeddings_sha256": None,
            "retriever": "hybrid",
            "candidate_k": 20,
            "rrf_k": 2,
            "limit": None,
            "release_id": "a1b56105-9611-4eef-b5de-f62191ac46f2",
        },
    }


def _fixture(root: Path) -> dict[str, str]:
    artifacts = {
        "runs/r1/candidates/candidates.jsonl": '{"query_id": "q"}\n',
        "runs/r1/reports/baseline/top20/metrics.jsonl": '{"ndcg": 1}\n',
        "e2e/full/answers.jsonl": '{"item_id": "a"}\n',
    }
    for relative, text in artifacts.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    _write(root / "runs/r1/run.json", _retrieval_v1())
    _write(root / "e2e/full/run.json", _e2e_v1())
    return artifacts


def test_migrate_rewrites_identity_and_keeps_artifacts(tmp_path: Path) -> None:
    artifacts = _fixture(tmp_path)

    lines = migrate_runs.migrate_root(
        tmp_path, tmp_path, apply=True, release_of=_release_of
    )

    assert len(lines) == 2
    assert (
        f"(release 74b91e77-22f7-4d4f-abe5-728967a161c5 → {NEW_RELEASE})"
        in "\n".join(lines)
    )
    e2e = json.loads((tmp_path / "e2e/full/run.json").read_text(encoding="utf-8"))
    assert e2e["identity_version"] == 2
    assert e2e["release_id"] == NEW_RELEASE
    assert "hydrate_window" not in e2e["retrieval"]
    record = load_run_record(tmp_path / "runs/r1/run.json")
    assert record.identity.release_id == NEW_RELEASE
    assert (tmp_path / "runs/r1/run.v1.json").is_file()
    assert (
        json.loads((tmp_path / "e2e/full/run.v1.json").read_text("utf-8")) == _e2e_v1()
    )
    for relative, text in artifacts.items():
        assert (tmp_path / relative).read_text(encoding="utf-8") == text


def test_migrate_dry_run_writes_nothing(tmp_path: Path) -> None:
    _fixture(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    lines = migrate_runs.migrate_root(
        tmp_path, tmp_path, apply=False, release_of=_release_of
    )

    assert len(lines) == 2
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_migrate_twice_changes_nothing_more(tmp_path: Path) -> None:
    _fixture(tmp_path)
    migrate_runs.migrate_root(tmp_path, tmp_path, apply=True, release_of=_release_of)

    again = migrate_runs.migrate_root(
        tmp_path, tmp_path, apply=True, release_of=_release_of
    )

    assert again == []


def test_migrate_keeps_a_run_without_corpus_on_no_release(tmp_path: Path) -> None:
    payload = {**_e2e_v1(), "release_id": "none"}
    _write(tmp_path / "closed-book/run.json", payload)

    lines = migrate_runs.migrate_root(
        tmp_path, tmp_path, apply=True, release_of=_release_of
    )

    assert "(release none → none)" in lines[0]


@pytest.mark.parametrize(
    ("run_name", "bundle"),
    [
        ("hybrid-qwen4b-v3-plain-p50-k20-rrf2", "formulary-plain"),
        ("hybrid-qwen4b-v3-sections-p50-k20-rrf2", "formulary-sections"),
        ("hybrid-qwen4b-v3-p50-k20-rrf2", "formulary"),
    ],
)
def test_bundle_is_taken_from_the_run_name(run_name: str, bundle: str) -> None:
    assert migrate_runs.bundle_name_for(run_name) == bundle


def test_open_run_v1_names_migration_script(tmp_path: Path) -> None:
    _write(tmp_path / "run.json", _e2e_v1())
    identity = RunIdentity("g", "full", {}, NEW_RELEASE, {}, {}, {}, {})

    with pytest.raises(LegacyRunError, match=r"tools/migrate_runs\.py"):
        open_run(tmp_path, identity, commit=None)


def test_load_run_record_v1_names_migration_script(tmp_path: Path) -> None:
    _write(tmp_path / "run.json", _retrieval_v1())

    with pytest.raises(LegacyRunError, match=r"tools/migrate_runs\.py"):
        load_run_record(tmp_path / "run.json")
