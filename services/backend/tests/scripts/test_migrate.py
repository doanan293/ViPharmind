from pathlib import Path

import pytest
from alembic.config import Config

import migrate


def _capture_upgrades(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Config, str]]:
    calls: list[tuple[Config, str]] = []

    def upgrade(config: Config, revision: str) -> None:
        calls.append((config, revision))

    monkeypatch.setattr("alembic.command.upgrade", upgrade)
    return calls


def test_migrate_upgrades_to_head(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_upgrades(monkeypatch)
    assert migrate.main([]) == 0
    config, revision = calls[0]
    assert revision == "head"
    location = config.get_main_option("script_location")
    assert location is not None and location.endswith(":migrations")


def test_env_file_option_replaces_the_default_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / "production.env"
    env_file.write_text(
        "PHARMA_POSTGRES__DSN=postgresql+psycopg://prod:secret@neon.example/vipharmind\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("PHARMA_POSTGRES__DSN", raising=False)
    calls = _capture_upgrades(monkeypatch)
    assert migrate.main(["--env-file", str(env_file)]) == 0
    assert "neon.example" in calls[0][0].attributes["dsn"]
