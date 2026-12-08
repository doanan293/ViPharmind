"""Configuration files name the projects by their paths under `services/` and `lab/`.

A stale `backend/`, `frontend/` or `pharma-lab/` path in CI, pre-commit, compose,
Dockerfiles or the Vercel tooling makes a job silently skip or an image build without a file,
so every such file is checked here.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKED = (
    ".github/workflows/*.yml",
    ".pre-commit-config.yaml",
    ".gitignore",
    ".env.example",
    ".env.production.example",
    "services/backend/src/**/*.py",
    "devops/compose/*.yaml",
    "devops/docker/*",
    "devops/vercel/*.py",
    "devops/*.sh",
    "services/*/package.json",
    "services/backend/vercel.json",
    "AGENTS.md",
    "README.md",
    "devops/README.md",
)
# A bare project path (`backend/src`, not `services/backend/src` or `../backend`) ...
# (`./backend/` too: only a path that continues a longer one, like `../services/backend/`, is fine.)
BARE_PATH = re.compile(r"(?<![\w/-])(?<!\.\.)(?:backend|frontend|pharma-lab)/")
# ... or a project passed to a tool as a directory or a CI matrix entry.
BARE_ARGUMENT = re.compile(
    r"(?:--directory|--prefix|working-directory:|\bcd)\s+(?:backend|frontend|pharma-lab)\b"
    r"|\.\./pharma-lab\b"
    r"|\((?:backend|frontend|pharma-lab)(?:\|[\w-]+)*\)/"
    r"|==\s*['\"](?:backend|frontend|pharma-lab)['\"]"
    r"|project:\s*\[[^\]]*(?<![/\w-])(?:backend|pharma-lab)\b"
)


def _files() -> list[Path]:
    return sorted(
        path for pattern in CHECKED for path in ROOT.glob(pattern) if path.is_file()
    )


def test_config_files_use_the_new_project_paths() -> None:
    offenders = [
        f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
        for path in _files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if BARE_PATH.search(line) or BARE_ARGUMENT.search(line)
    ]
    assert offenders == []


REMOVED_CLI = re.compile(
    r"pharma-agent[\"',\s]+(?:serve|superadmin|corpus|migrate|ask|check|cleanup)\b"
)
HISTORICAL = ("docs/superpowers/", "uv.lock")


def test_nothing_calls_the_removed_pharma_agent_command() -> None:
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    offenders = [
        f"{name}:{number}: {line.strip()}"
        for name in tracked
        if not name.startswith(HISTORICAL) and (ROOT / name).is_file()
        for number, line in enumerate(
            (ROOT / name).read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        )
        if REMOVED_CLI.search(line)
    ]
    assert offenders == []
