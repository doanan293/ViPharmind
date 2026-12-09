"""Query parameters of paged lists and the empty 204 response, shared by every router."""

from typing import Annotated

from fastapi import Query, Response, status

MAX_PAGE_SIZE = 100
MAX_CURSOR_LENGTH = 512

Cursor = Annotated[
    str | None,
    Query(
        max_length=MAX_CURSOR_LENGTH,
        description="`next_cursor` of the previous page; omit for the first page",
    ),
]
PageSize = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]


def no_content() -> Response:
    """An empty 204 No Content response."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)
