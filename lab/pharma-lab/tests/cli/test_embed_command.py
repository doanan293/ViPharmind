from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

import pharma_lab.cli.commands.embed as embed_command
from pharma_lab.cli.app import app

runner = CliRunner()


def test_query_embedding_benchmark_rejects_local_backend():
    result = runner.invoke(
        app,
        ["embed", "queries", "--backend", "local", "--benchmark"],
    )

    assert result.exit_code != 0
    assert result.exit_code == 2


def test_query_embedding_passes_kaggle_account_to_request(monkeypatch):
    captured = {}

    class FakeBackend:
        def run(self, request):
            captured["request"] = request
            return SimpleNamespace(
                cache_path=Path("cache.jsonl"),
                subset_sha256=None,
                actions=(),
                incomplete=False,
            )

    monkeypatch.setattr(embed_command, "query_backend", lambda _backend: FakeBackend())
    result = runner.invoke(
        app,
        ["embed", "queries", "--backend", "kaggle", "--kaggle-account", "acc3"],
    )

    assert result.exit_code == 0
    assert captured["request"].kaggle_account == "acc3"


def test_query_embedding_passes_parallel_and_drain(monkeypatch):
    captured = {}

    class FakeBackend:
        def run(self, request):
            captured["request"] = request
            return SimpleNamespace(
                cache_path=Path("cache.jsonl"),
                subset_sha256=None,
                actions=(),
                incomplete=False,
            )

    monkeypatch.setattr(embed_command, "query_backend", lambda _backend: FakeBackend())
    result = runner.invoke(
        app,
        [
            "embed",
            "queries",
            "--backend",
            "kaggle",
            "--kaggle-account",
            "acc1,acc3",
            "--parallel",
            "3",
            "--drain",
        ],
    )

    assert result.exit_code == 0
    assert captured["request"].kaggle_account == "acc1,acc3"
    assert (captured["request"].parallel, captured["request"].drain) == (3, True)


def test_query_embedding_says_which_backends_it_supports() -> None:
    result = CliRunner().invoke(
        app,
        [
            "embed",
            "queries",
            "--backend",
            "openrouter",
            "--model",
            "qwen3-embedding:4b-q8_0",
        ],
    )

    assert result.exit_code != 0
    assert "supports --backend local or kaggle, not openrouter" in result.output
