"""Keyset pagination and the hex ids the API uses for rows."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, DateTime, Uuid, literal, tuple_
from sqlalchemy.orm import InstrumentedAttribute


def hex_uuid(value: str) -> uuid.UUID | None:
    """The UUID written as 32 hex digits in `value`, or None when it is not one."""
    try:
        return uuid.UUID(hex=value)
    except ValueError:
        return None


def older_than(
    at_column: InstrumentedAttribute[Any] | ColumnElement[Any],
    id_column: InstrumentedAttribute[Any] | ColumnElement[Any],
    at: datetime,
    key: uuid.UUID,
) -> ColumnElement[bool]:
    """Rows after the cursor `(at, key)` in `(at desc, id desc)` order.

    A row-value comparison, so Postgres walks the matching `(…, at, id)` index; ties on
    `at` are broken by id.
    """
    return tuple_(at_column, id_column) < tuple_(
        literal(at, DateTime(timezone=True)), literal(key, Uuid())
    )
