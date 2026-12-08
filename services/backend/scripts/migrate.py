"""Apply the Postgres migrations: `uv run python scripts/migrate.py [revision]`."""

from collections.abc import Sequence

from alembic import command

from _env import build_parser, load_settings
from pharma_agent.infra.persistence.postgres.alembic_config import alembic_config


def main(argv: Sequence[str] | None = None) -> int:
    """Upgrade the database to `revision` (default `head`)."""
    parser = build_parser("Apply the Postgres migrations")
    parser.add_argument("revision", nargs="?", default="head", help="Alembic revision")
    args = parser.parse_args(argv)
    command.upgrade(
        alembic_config(load_settings(args.env_file).postgres.dsn), args.revision
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
