import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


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


def test_backend_has_no_console_scripts() -> None:
    """Operations run as scripts in `scripts/`, so the package ships no CLI."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "scripts" not in config["project"]
    assert not (ROOT / "src" / "pharma_agent" / "cli.py").exists()
