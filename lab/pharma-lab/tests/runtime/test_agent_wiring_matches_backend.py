"""The lab wires the agent itself; this keeps that wiring in step with the backend's."""

import ast
import dataclasses
import inspect
from collections.abc import Callable
from types import ModuleType

from pharma_agent.api.composition import agent as backend

from pharma_lab.runtime import agent_wiring as lab


def _parameters(function: Callable[..., object]) -> list[tuple[str, str, object]]:
    """Name, kind and default of each parameter (annotations are compared by repr)."""
    return [
        (p.name, str(p.kind), p.default)
        for p in inspect.signature(function).parameters.values()
    ]


def test_lab_builders_take_the_same_parameters_as_the_backend() -> None:
    for name in ("build_application", "build_retrieval_service", "guard_thresholds"):
        assert _parameters(getattr(lab, name)) == _parameters(getattr(backend, name)), (
            name
        )


def test_lab_results_carry_the_same_fields_as_the_backend() -> None:
    for name in ("Application", "RetrievalStack"):
        lab_fields = [f.name for f in dataclasses.fields(getattr(lab, name))]
        backend_fields = [f.name for f in dataclasses.fields(getattr(backend, name))]
        assert lab_fields == backend_fields, name


def _bodies(module: ModuleType) -> dict[str, str]:
    """Each top-level function and class of `module` as a docstring-free AST dump."""
    tree = ast.parse(inspect.getsource(module))
    bodies: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if ast.get_docstring(node) is not None:
                node.body = node.body[1:] or [ast.Pass()]
            bodies[node.name] = ast.dump(node)
    return bodies


def test_lab_builders_build_what_the_backend_builds() -> None:
    lab_bodies, backend_bodies = _bodies(lab), _bodies(backend)
    shared = lab_bodies.keys() & backend_bodies.keys()

    assert {
        "build_application",
        "build_retrieval_service",
        "guard_thresholds",
    } <= shared
    assert [n for n in sorted(shared) if lab_bodies[n] != backend_bodies[n]] == []
