"""Which constraint an IntegrityError broke, so adapters map each one to its own error."""

import psycopg
from sqlalchemy.exc import IntegrityError


def violated_constraint(exc: IntegrityError) -> str | None:
    """The name of the constraint Postgres reported, or None if it named none."""
    original = exc.orig
    if isinstance(original, psycopg.Error):
        return original.diag.constraint_name
    return None
