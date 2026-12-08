"""Write the OpenAPI document without running the server: `scripts/export_openapi.py --output FILE`."""

from collections.abc import Sequence
from pathlib import Path

from _env import build_parser, say
from pharma_agent.api.app import create_app
from pharma_agent.api.openapi import openapi_export_settings, render_openapi


def main(argv: Sequence[str] | None = None) -> int:
    """Render the OpenAPI document of the API to `--output`."""
    parser = build_parser("Write the OpenAPI document of the HTTP API to a file")
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="File to write, for example ../frontend/openapi.json",
    )
    args = parser.parse_args(argv)
    document = render_openapi(create_app(openapi_export_settings()))
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8", newline="\n")
    say(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
