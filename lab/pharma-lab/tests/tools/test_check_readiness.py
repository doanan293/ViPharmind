import importlib.util
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from pharma_lab.models.runtime.catalog import MODEL_CATALOG, ModelSpec

TOOL = Path(__file__).resolve().parents[2] / "tools" / "check_readiness.py"
_SPEC = importlib.util.spec_from_file_location("check_readiness", TOOL)
assert _SPEC is not None and _SPEC.loader is not None
check_readiness = importlib.util.module_from_spec(_SPEC)
sys.modules["check_readiness"] = check_readiness
_SPEC.loader.exec_module(check_readiness)

QWEN = MODEL_CATALOG["qwen3.5:9b-q8_0"]


def _by_name(checks: list[Any], name: str) -> Any:
    return next(check for check in checks if check.name == name)


def test_missing_golden_is_missing(tmp_path: Path) -> None:
    checks = check_readiness.check_data(tmp_path)

    golden = _by_name(checks, "evaluation/e2e/golden_e2e.jsonl")
    assert golden.status == "missing"
    assert "evaluation/e2e/golden_e2e.jsonl" in golden.detail


def test_formulary_bundle_needs_sections_and_colloquial(tmp_path: Path) -> None:
    bundle = tmp_path / "corpus" / "formulary"
    bundle.mkdir(parents=True)
    (bundle / "colloquial_mappings.json").write_text("{}", "utf-8")

    checks = check_readiness.check_data(tmp_path)

    assert _by_name(checks, "corpus/formulary/sections.jsonl").status == "missing"
    assert _by_name(checks, "corpus/formulary/colloquial_mappings.json").status == "ok"


def test_model_size_must_match_catalog() -> None:
    listing = {QWEN.gguf_dataset_slug: {"qwen3.5-9b-q8_0.gguf": QWEN.byte_size - 1}}

    checks = check_readiness.check_models([QWEN], listing)

    assert checks[0].status == "missing"


def test_model_with_catalog_size_is_ok() -> None:
    listing = {QWEN.gguf_dataset_slug: {"qwen3.5-9b-q8_0.gguf": QWEN.byte_size}}

    assert check_readiness.check_models([QWEN], listing)[0].status == "ok"


def test_unset_openrouter_key_is_owner_action() -> None:
    checks = check_readiness.check_keys({"PATH": ""})

    key = _by_name(checks, "OPENROUTER_API_KEY")
    assert key.status == "owner"
    assert "not set" in key.detail


def test_set_openrouter_key_is_never_printed() -> None:
    checks = check_readiness.check_keys({"OPENROUTER_API_KEY": "sk-secret-value"})

    assert "sk-secret-value" not in repr(checks)
    assert _by_name(checks, "OPENROUTER_API_KEY").status == "ok"


def test_claude_code_judge_is_ok_with_binary_and_no_token(tmp_path: Path) -> None:
    binary = tmp_path / "claude"
    binary.write_text("#!/bin/sh\n", "utf-8")
    binary.chmod(0o755)

    with_binary = check_readiness.check_keys({"PATH": str(tmp_path)})
    no_binary = check_readiness.check_keys({"PATH": ""})

    assert _by_name(with_binary, "claude-code judge").status == "ok"
    assert _by_name(no_binary, "claude-code judge").status == "owner"
    assert "not on PATH" in _by_name(no_binary, "claude-code judge").detail


def test_kaggle_error_text_is_in_model_detail() -> None:
    errors = {QWEN.gguf_dataset_slug: "403 Forbidden"}

    checks = check_readiness.check_models([QWEN], {}, errors)

    assert checks[0].status == "missing"
    assert "403 Forbidden" in checks[0].detail


def _fake_lister(
    catalog: Sequence[ModelSpec], env: Mapping[str, str]
) -> tuple[dict[str, dict[str, int]], dict[str, str]]:
    listing: dict[str, dict[str, int]] = {}
    for spec in catalog:
        files = listing.setdefault(spec.gguf_dataset_slug, {})
        files[spec.canonical_filename] = spec.byte_size
    return listing, {}


def test_main_exits_1_when_a_check_is_missing(tmp_path: Path) -> None:
    code = check_readiness.main({"PATH": ""}, tmp_path, _fake_lister)

    assert code == 1


def test_main_exits_0_when_nothing_is_missing(tmp_path: Path) -> None:
    for path in check_readiness._expected_files():
        target = tmp_path / path.relative_to(check_readiness.DATA_DIR)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x", "utf-8")
    for path in check_readiness._expected_cache_dirs():
        target = tmp_path / path.relative_to(check_readiness.DATA_DIR)
        target.mkdir(parents=True, exist_ok=True)
        (target / "entry").write_text("x", "utf-8")
    binary = tmp_path / "claude"
    binary.write_text("#!/bin/sh\n", "utf-8")
    binary.chmod(0o755)
    env = {
        "PATH": str(tmp_path),
        "KAGGLE_ACC1_USERNAME": "user",
        "KAGGLE_ACC1_API_TOKEN": "token",
        "OPENROUTER_API_KEY": "key",
    }

    assert check_readiness.main(env, tmp_path, _fake_lister) == 0


def test_parse_dataset_files_reads_name_and_size() -> None:
    output = "Warning: old\nname,size,creationDate\na.gguf,12,2026-10-19 06:00:58\n"

    assert check_readiness.parse_dataset_files(output) == {"a.gguf": 12}


@pytest.mark.parametrize("output", ["", "no table here"])
def test_parse_dataset_files_without_table_is_empty(output: str) -> None:
    assert check_readiness.parse_dataset_files(output) == {}
