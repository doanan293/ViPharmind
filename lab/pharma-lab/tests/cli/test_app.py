"""The command tree of `pharma-lab`: every workflow keeps its commands, and each one loads."""

import pytest
import typer
from typer.testing import CliRunner

from pharma_lab.cli.app import app

runner = CliRunner()

# The command list before the lab packages moved by workflow; a move must not drop one.
COMMANDS = [
    "build",
    "bundle embed",
    "bundle export",
    "bundle load",
    "bundle rechunk",
    "data pull",
    "data push",
    "doctor",
    "e2e calibration export",
    "e2e calibration refresh",
    "e2e calibration score",
    "e2e citations",
    "e2e compare",
    "e2e decision-probe",
    "e2e decision-set build",
    "e2e decision-set guard-draft",
    "e2e decision-set score",
    "e2e golden answerable-candidates",
    "e2e golden build",
    "e2e golden check",
    "e2e golden draft",
    "e2e golden multi-hop-candidates",
    "e2e golden multi-turn-candidates",
    "e2e golden pharmacist-pack",
    "e2e golden pharmacist-score",
    "e2e golden resample",
    "e2e golden sample",
    "e2e judge",
    "e2e rejudge-citations",
    "e2e report",
    "e2e run",
    "e2e status",
    "embed queries",
    "evaluation assemble",
    "evaluation build",
    "evaluation judgments",
    "kaggle status",
    "metrics select",
    "rerank",
    "retrieve",
    "source crawl",
    "validate",
]


def _leaf_commands(command: object, prefix: tuple[str, ...] = ()) -> list[str]:
    children = getattr(command, "commands", None)
    if not children:
        return [" ".join(prefix)]
    return [
        leaf
        for name in sorted(children)
        for leaf in _leaf_commands(children[name], (*prefix, name))
    ]


def test_the_app_lists_every_workflow_command() -> None:
    assert _leaf_commands(typer.main.get_command(app)) == COMMANDS


@pytest.mark.parametrize("command", ["", *COMMANDS])
def test_every_command_prints_its_help(command: str) -> None:
    result = runner.invoke(app, [*command.split(), "--help"])

    assert result.exit_code == 0, result.output
    assert "Usage:" in result.output
