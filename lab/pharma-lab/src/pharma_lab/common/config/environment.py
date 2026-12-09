from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

from pharma_lab.common.config.paths import REPO_ROOT

# The repository's single .env (see .env.example at the repository root).
PROJECT_ENV_FILE = REPO_ROOT / ".env"
# Settings (the lab's LAB_*, the backend's PHARMA_*) stay in the file a command names with
# --env-file; a process variable would override it key by key.
SETTINGS_OWNED_PREFIXES = ("LAB_", "PHARMA_", "CRON_SECRET")


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    path = Path(path)
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not key or not key.replace("_", "a").isalnum():
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key] = value
    return values


def load_project_env(
    path: Path = PROJECT_ENV_FILE,
    environ: MutableMapping[str, str] | None = None,
) -> None:
    target = os.environ if environ is None else environ
    for key, value in parse_env_file(path).items():
        if not key.startswith(SETTINGS_OWNED_PREFIXES):
            target.setdefault(key, value)
