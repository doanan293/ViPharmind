"""Where settings come from: init > environment > .env > settings.yaml > defaults."""

import re
from pathlib import Path

import pytest
from pydantic import BaseModel, SecretStr
from pydantic_settings import YamlConfigSettingsSource

from pharma_agent.shared import settings as settings_module
from pharma_agent.shared.settings import Settings, repo_env_file, settings_yaml_path

# Fields whose value is the same in every deployment; everything else is per-deployment
# and stays in the environment. A bare section name means every field in it.
YAML_OWNED = [
    "llm.timeout_seconds",
    "llm.max_retries",
    "llm.decision_timeout_seconds",
    "llm.decision_total_seconds",
    "retrieval.mode",
    "retrieval.prefetch_k",
    "retrieval.rrf_k",
    "retrieval.candidate_k",
    "retrieval.max_concurrent_searches",
    "retrieval.embedding.timeout_seconds",
    "retrieval.embedding.max_retries",
    "retrieval.rerank.top_n",
    "retrieval.rerank.max_candidates",
    "retrieval.rerank.timeout_seconds",
    "retrieval.rerank.max_concurrent",
    "budget",
    "auth.session_lifetime_seconds",
    "auth.code_sends_per_ip_per_hour",
    "auth.login_failures_per_window",
    "memory",
    "corpus",
    "jobs.max_attempts",
    "jobs.stale_after_seconds",
    "quotas",
    "email.timeout_seconds",
    "sms.allowed_country_codes",
    "qdrant.timeout_seconds",
]
# Whole words, so `max_tokens` (a limit) is not mistaken for a credential.
SECRET_NAME = re.compile(r"(^|[._])(secret|password|dsn|token)($|[._])|api_key")


def _leaf_paths(model: type[BaseModel], prefix: str = "") -> dict[str, bool]:
    """Dotted path of every leaf field -> whether it is a SecretStr."""
    paths: dict[str, bool] = {}
    for name, field in model.model_fields.items():
        annotation = field.annotation
        path = f"{prefix}{name}"
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            paths.update(_leaf_paths(annotation, f"{path}."))
        else:
            secret = annotation is SecretStr or SecretStr in getattr(
                annotation, "__args__", ()
            )
            paths[path] = secret
    return paths


def _yaml_paths(document: dict[str, object], prefix: str = "") -> set[str]:
    paths: set[str] = set()
    for key, value in document.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            paths |= _yaml_paths(value, f"{path}.")
        else:
            paths.add(path)
    return paths


def _document() -> dict[str, object]:
    source = YamlConfigSettingsSource(
        Settings, yaml_file=settings_yaml_path(), yaml_file_encoding="utf-8"
    )
    return dict(source())


def test_yaml_holds_no_secret_field() -> None:
    fields = _leaf_paths(Settings)
    in_yaml = _yaml_paths(_document())
    assert not [path for path in in_yaml if fields.get(path)]
    assert not [path for path in in_yaml if SECRET_NAME.search(path)]


def test_yaml_keys_are_settings_fields() -> None:
    assert _yaml_paths(_document()) <= set(_leaf_paths(Settings))


def test_yaml_holds_exactly_the_yaml_owned_fields() -> None:
    expected = {
        path
        for path in _leaf_paths(Settings)
        if any(path == owned or path.startswith(f"{owned}.") for owned in YAML_OWNED)
    }
    assert _yaml_paths(_document()) == expected


def test_environment_overrides_yaml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMA_RETRIEVAL__PREFETCH_K", "7")
    settings = Settings(_env_file=None)
    assert settings.retrieval.prefetch_k == 7
    assert (
        settings.retrieval.rrf_k == 2
    )  # the rest of the section still comes from YAML


def test_settings_file_variable_replaces_the_yaml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = tmp_path / "other.yaml"
    other.write_text("retrieval:\n  candidate_k: 11\n", encoding="utf-8")
    monkeypatch.setenv("PHARMA_SETTINGS_FILE", str(other))
    assert Settings(_env_file=None).retrieval.candidate_k == 11


def test_yaml_found_outside_the_working_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHARMA_SETTINGS_FILE", raising=False)
    path = settings_yaml_path()
    assert path.is_file()
    assert path.parent == Path(settings_module.__file__).resolve().parent.parent
    retrieval = _document()["retrieval"]
    assert isinstance(retrieval, dict)
    assert Settings(_env_file=None).retrieval.prefetch_k == retrieval["prefetch_k"]


def test_root_env_is_read_from_any_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    found = repo_env_file()
    assert found is not None and found.name == ".env"
    assert (found.parent / "uv.lock").is_file()
    assert Settings.model_config["env_file"] == found


def test_env_file_values_beat_yaml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PHARMA_RETRIEVAL__PREFETCH_K", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("PHARMA_RETRIEVAL__PREFETCH_K=9\n", encoding="utf-8")
    assert Settings(_env_file=env_file).retrieval.prefetch_k == 9


def test_an_explicit_settings_file_that_does_not_exist_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHARMA_SETTINGS_FILE", str(tmp_path / "typo.yaml"))
    with pytest.raises(FileNotFoundError, match="PHARMA_SETTINGS_FILE"):
        settings_yaml_path()


def test_code_defaults_equal_the_yaml_where_the_yaml_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A process that cannot see settings.yaml (a zipped kernel) behaves the same."""
    monkeypatch.delenv("PHARMA_SETTINGS_FILE", raising=False)
    with_yaml = Settings(_env_file=None).model_dump(mode="json")
    monkeypatch.setattr(settings_module, "_PACKAGE_DIR", tmp_path)
    without_yaml = Settings(_env_file=None).model_dump(mode="json")
    assert without_yaml == with_yaml
