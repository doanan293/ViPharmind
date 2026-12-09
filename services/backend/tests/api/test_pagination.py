from typing import Any

from fastapi import Response

from pharma_agent.api.pagination import MAX_CURSOR_LENGTH, MAX_PAGE_SIZE, no_content
from tests.api.harness import build_harness


def query_parameters(name: str) -> list[tuple[str, dict[str, Any]]]:
    paths = build_harness().app.openapi()["paths"]
    return [
        (f"{method.upper()} {path}", parameter)
        for path, operations in paths.items()
        for method, operation in operations.items()
        for parameter in operation.get("parameters", [])
        if parameter["in"] == "query" and parameter["name"] == name
    ]


def test_every_cursor_parameter_has_the_same_bound_and_description() -> None:
    cursors = query_parameters("cursor")
    assert len(cursors) >= 4
    for route, parameter in cursors:
        schema = parameter["schema"]["anyOf"][0]
        assert schema["maxLength"] == MAX_CURSOR_LENGTH, route
        assert "next_cursor" in parameter.get("description", ""), route


def test_every_page_size_parameter_has_the_same_bounds() -> None:
    limits = query_parameters("limit")
    assert len(limits) >= 4
    for route, parameter in limits:
        assert parameter["schema"]["minimum"] == 1, route
        assert parameter["schema"]["maximum"] == MAX_PAGE_SIZE, route


def test_no_content_is_an_empty_204() -> None:
    response = no_content()
    assert isinstance(response, Response)
    assert response.status_code == 204
    assert response.body == b""
