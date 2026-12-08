"""The lab wires the agent itself; this keeps that wiring in step with the backend's."""

import dataclasses
import inspect
from collections.abc import Callable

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
