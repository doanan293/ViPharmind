"""Print whether the data, models and keys the research needs are on this machine.

Each line is `ok`, `missing` (data or setup to fix) or `owner` (a key or credential the
owner has to provide). The exit code is 1 when any check is `missing`. Secret values are
never printed, only "set" or "not set".

usage (from lab/pharma-lab/): uv run python tools/check_readiness.py
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pharma_lab.config.environment import PROJECT_ENV_FILE, parse_env_file
from pharma_lab.config.paths import (
    BUNDLE_DIR,
    CACHE_DIR,
    DATA_DIR,
    EVALUATION_DIR,
    GOLDEN_E2E_PATH,
)
from pharma_lab.integrations.kaggle.api import (
    KaggleCommandRunner,
    dataset_files_command,
)
from pharma_lab.integrations.kaggle.config import (
    profile_runner_environment,
    resolve_account_profile,
)
from pharma_lab.runtime.catalog import (
    EMBEDDING_MODELS,
    MODEL_CATALOG,
    ModelSpec,
)

Status = Literal["ok", "missing", "owner"]

KAGGLE_PROFILE = "acc1"
KAGGLE_DATASET_OWNER = "doanvanan0209"
KAGGLE_PROFILE_KEYS = ("KAGGLE_ACC1_USERNAME", "KAGGLE_ACC1_API_TOKEN")
OPENROUTER_KEY = "OPENROUTER_API_KEY"
CLAUDE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str


def _relative(path: Path) -> str:
    return path.relative_to(DATA_DIR).as_posix()


def _expected_files() -> list[Path]:
    embeddings = [
        BUNDLE_DIR / "embeddings" / f"{model.slug}.jsonl"
        for model in EMBEDDING_MODELS.values()
    ]
    return [
        BUNDLE_DIR / "sections.jsonl",
        BUNDLE_DIR / "colloquial_mappings.json",
        *embeddings,
        EVALUATION_DIR / "gold" / "section_retrieval_eval.jsonl",
        GOLDEN_E2E_PATH,
        EVALUATION_DIR / "calibration" / "judge_set.jsonl",
        EVALUATION_DIR / "calibration" / "guard_set.jsonl",
    ]


def _expected_cache_dirs() -> list[Path]:
    return [
        CACHE_DIR / "text_embeddings",
        CACHE_DIR / "query_embeddings",
        CACHE_DIR / "rerank_scores",
    ]


def check_data(data_dir: Path) -> list[Check]:
    """Check that the key data artifacts exist under `data_dir`."""
    checks: list[Check] = []
    for path in _expected_files():
        relative = _relative(path)
        target = data_dir / relative
        if target.is_file() and target.stat().st_size > 0:
            checks.append(Check(relative, "ok", "present"))
        else:
            detail = f"{relative} is not in {data_dir}"
            checks.append(Check(relative, "missing", detail))
    for path in _expected_cache_dirs():
        relative = _relative(path)
        target = data_dir / relative
        if target.is_dir() and any(target.iterdir()):
            checks.append(Check(relative, "ok", "present"))
        else:
            checks.append(Check(relative, "missing", f"{relative} is empty or absent"))
    return checks


def check_models(
    catalog: Sequence[ModelSpec],
    files_on_kaggle: Mapping[str, Mapping[str, int]],
) -> list[Check]:
    """Compare each catalog model with the file listing of its Kaggle dataset.

    `files_on_kaggle` maps a dataset slug to its file names and byte sizes.
    """
    checks: list[Check] = []
    for spec in catalog:
        name = spec.canonical_filename
        slug = spec.gguf_dataset_slug
        files = files_on_kaggle.get(slug)
        if files is None:
            checks.append(Check(name, "missing", f"dataset {slug} not found on Kaggle"))
        elif name not in files:
            checks.append(Check(name, "missing", f"{name} not in {slug}"))
        elif files[name] != spec.byte_size:
            detail = f"{files[name]} bytes on Kaggle, catalog says {spec.byte_size}"
            checks.append(Check(name, "missing", detail))
        else:
            checks.append(Check(name, "ok", f"{spec.byte_size} bytes"))
    return checks


def check_keys(env: Mapping[str, str]) -> list[Check]:
    """Check the keys and tools of the experiments; values are never reported."""
    checks: list[Check] = []
    for key in KAGGLE_PROFILE_KEYS:
        if env.get(key):
            checks.append(Check(key, "ok", "set"))
        else:
            checks.append(Check(key, "missing", "not set"))
    if env.get(OPENROUTER_KEY):
        checks.append(Check(OPENROUTER_KEY, "ok", "set"))
    else:
        checks.append(Check(OPENROUTER_KEY, "owner", "not set; the owner provides it"))
    has_binary = shutil.which("claude", path=env.get("PATH", "")) is not None
    has_token = bool(env.get(CLAUDE_TOKEN))
    if has_binary and has_token:
        detail = f"claude on PATH, {CLAUDE_TOKEN} set"
        checks.append(Check("claude-code judge", "ok", detail))
    else:
        binary = "claude on PATH" if has_binary else "claude not on PATH"
        token = f"{CLAUDE_TOKEN} set" if has_token else f"{CLAUDE_TOKEN} not set"
        checks.append(Check("claude-code judge", "owner", f"{binary}, {token}"))
    return checks


def parse_dataset_files(output: str) -> dict[str, int]:
    """Parse `kaggle datasets files -v` CSV output into file name to byte size."""
    lines = output.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.casefold().startswith("name,")),
        None,
    )
    if start is None:
        return {}
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    return {row["name"]: int(row["size"]) for row in reader if row.get("size")}


def list_kaggle_files(
    catalog: Sequence[ModelSpec], env: Mapping[str, str]
) -> dict[str, dict[str, int]]:
    """List the files of every catalog dataset with the `acc1` Kaggle profile."""
    profile = resolve_account_profile(KAGGLE_PROFILE, env)
    if profile is None:
        return {}
    runner = KaggleCommandRunner(environment=profile_runner_environment(profile, env))
    listing: dict[str, dict[str, int]] = {}
    for spec in catalog:
        reference = f"{KAGGLE_DATASET_OWNER}/{spec.gguf_dataset_slug}"
        try:
            output = runner.run(dataset_files_command(reference), capture_output=True)
        except Exception:
            continue
        listing[spec.gguf_dataset_slug] = parse_dataset_files(output)
    return listing


def main(argv: Sequence[str] | None = None) -> int:
    """Run every check, print one line each and return 1 when any is `missing`."""
    del argv
    env = {
        **parse_env_file(PROJECT_ENV_FILE),
        **{key: value for key, value in os.environ.items() if value},
    }
    catalog = list(MODEL_CATALOG.values())
    try:
        files_on_kaggle = list_kaggle_files(catalog, env)
    except ValueError as error:
        print(f"kaggle: {error}")
        files_on_kaggle = {}
    checks = [
        *check_data(DATA_DIR),
        *check_models(catalog, files_on_kaggle),
        *check_keys(env),
    ]
    for check in checks:
        print(f"{check.status:<8}{check.name}  {check.detail}")
    return 1 if any(check.status == "missing" for check in checks) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
