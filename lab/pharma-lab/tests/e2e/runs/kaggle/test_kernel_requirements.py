from __future__ import annotations

from pathlib import Path

from pharma_lab.e2e.runs.kaggle.kaggle_run import _requirements

KERNEL_LIBRARIES = ("qdrant-client", "openai", "pydantic", "langgraph")


def test_kernel_requirements_carry_the_lab_runtime_libraries(tmp_path: Path) -> None:
    target = tmp_path / "lab_requirements.txt"

    _requirements(target)

    names = {
        line.split("==")[0].strip().lower()
        for line in target.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    }
    assert set(KERNEL_LIBRARIES) <= names
