import importlib.util
import sys
from pathlib import Path

import pytest

from pharma_lab.runtime.catalog import MODEL_CATALOG

TOOL = Path(__file__).resolve().parents[2] / "tools" / "check_readiness.py"
_SPEC = importlib.util.spec_from_file_location("check_readiness", TOOL)
assert _SPEC is not None and _SPEC.loader is not None
check_readiness = importlib.util.module_from_spec(_SPEC)
sys.modules["check_readiness"] = check_readiness
_SPEC.loader.exec_module(check_readiness)

QWEN = MODEL_CATALOG["qwen3.5:9b-q8_0"]


def _by_name(checks: list, name: str):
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


def test_claude_code_judge_needs_claude_binary_and_token(tmp_path: Path) -> None:
    binary = tmp_path / "claude"
    binary.write_text("#!/bin/sh\n", "utf-8")
    binary.chmod(0o755)
    token = "oauth-secret-token"

    no_binary = check_readiness.check_keys(
        {"PATH": "", "CLAUDE_CODE_OAUTH_TOKEN": token}
    )
    no_token = check_readiness.check_keys({"PATH": str(tmp_path)})
    both = check_readiness.check_keys(
        {"PATH": str(tmp_path), "CLAUDE_CODE_OAUTH_TOKEN": token}
    )

    assert _by_name(no_binary, "claude-code judge").status == "owner"
    assert _by_name(no_token, "claude-code judge").status == "owner"
    assert _by_name(both, "claude-code judge").status == "ok"
    assert token not in repr([no_binary, no_token, both])


def test_parse_dataset_files_reads_name_and_size() -> None:
    output = "Warning: old\nname,size,creationDate\na.gguf,12,2026-10-19 06:00:58\n"

    assert check_readiness.parse_dataset_files(output) == {"a.gguf": 12}


@pytest.mark.parametrize("output", ["", "no table here"])
def test_parse_dataset_files_without_table_is_empty(output: str) -> None:
    assert check_readiness.parse_dataset_files(output) == {}
