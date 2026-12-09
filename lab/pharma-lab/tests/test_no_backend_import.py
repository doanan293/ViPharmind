from __future__ import annotations

import re
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
SEARCHED = ("src", "tests", "tools", "demo", "experiments")
IMPORT = re.compile(r"^\s*(?:import|from)\s+pharma_agent\b", re.MULTILINE)


def test_no_file_imports_pharma_agent() -> None:
    offenders = [
        str(path.relative_to(LAB_ROOT))
        for name in SEARCHED
        for path in sorted((LAB_ROOT / name).rglob("*.py"))
        if IMPORT.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []


def test_pyproject_does_not_depend_on_the_backend() -> None:
    text = (LAB_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "pharma-agent" not in text
