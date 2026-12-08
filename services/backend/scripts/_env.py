"""Shared helpers for the operations scripts: settings, output and argument parsing."""

import argparse
import sys
from pathlib import Path

from pharma_agent.shared.settings import Settings


def say(text: str = "", *, err: bool = False) -> None:
    """Write one line to stdout, or to stderr when `err` is set."""
    stream = sys.stderr if err else sys.stdout
    stream.write(f"{text}\n")


def _existing_file(value: str) -> Path:
    """An argparse type: a path that must be a file, so a typo cannot fall back to defaults."""
    path = Path(value)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"{value} is not a file")
    return path


def build_parser(description: str) -> argparse.ArgumentParser:
    """An argument parser that already knows `--env-file`."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--env-file",
        type=_existing_file,
        default=None,
        help="Read PHARMA_* from this file instead of .env (for example .env.production)",
    )
    return parser


def load_settings(env_file: Path | None) -> Settings:
    """Settings from `env_file` when given, otherwise from the environment and .env."""
    return Settings() if env_file is None else Settings(_env_file=env_file)
