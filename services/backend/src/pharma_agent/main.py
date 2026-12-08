"""Starts the HTTP API: `uv run python -m pharma_agent.main` (the Docker image does the same)."""

import argparse
from collections.abc import Sequence

import uvicorn

from pharma_agent.shared.settings import Settings


def main(argv: Sequence[str] | None = None) -> None:
    """Run the API with uvicorn; `--host` and `--port` default to the settings."""
    parser = argparse.ArgumentParser(description="Run the pharma agent HTTP API")
    parser.add_argument("--host", help="bind address (default: settings)")
    parser.add_argument("--port", type=int, help="port (default: settings)")
    parser.add_argument(
        "--reload", action="store_true", help="reload on code changes (development)"
    )
    args = parser.parse_args(argv)
    api = Settings().api
    uvicorn.run(
        "pharma_agent.api.app:create_app",
        factory=True,
        host=args.host or api.host,
        port=args.port or api.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
