import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def _is_test_module(path: Path) -> bool:
    name = path.name
    return (
        name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
    )


def test_src_holds_no_test_modules() -> None:
    """pytest collects tests/ only, so a test under src/ would never run."""
    stray = sorted(
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if _is_test_module(path)
    )
    assert stray == []


PACKAGES = {
    "agents",
    "archive",
    "bundle",
    "cli",
    "common",
    "corpus",
    "e2e",
    "kaggle",
    "models",
    "retrieval",
}


def test_top_level_packages_are_the_workflows() -> None:
    """pharma_lab holds one package per workflow layer and no loose modules."""
    root = SRC / "pharma_lab"
    entries = {
        path.name
        for path in root.iterdir()
        if path.name not in {"__init__.py", "__pycache__", "py.typed"}
    }
    assert entries == PACKAGES


LAB_ROOT = SRC.parent
IMPORTS_EXPERIMENTS = re.compile(r"^\s*(?:import|from)\s+experiments\b", re.MULTILINE)


def test_nothing_imports_experiments() -> None:
    """experiments/ holds throwaway scripts; package code and tests never depend on them."""
    assert (LAB_ROOT / "experiments").is_dir()
    offenders = sorted(
        path.relative_to(LAB_ROOT).as_posix()
        for name in ("src", "tests")
        for path in (LAB_ROOT / name).rglob("*.py")
        if IMPORTS_EXPERIMENTS.search(path.read_text(encoding="utf-8"))
    )
    assert offenders == []
