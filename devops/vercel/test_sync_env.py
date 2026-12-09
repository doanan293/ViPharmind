"""`sync_env.select` pushes the right variables to each Vercel project."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SYNC_ENV = Path(__file__).with_name("sync_env.py")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_env", SYNC_ENV)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_selects_backend_and_frontend_variables() -> None:
    sync_env = _load()
    env = {
        "PHARMA_POSTGRES__DSN": "postgresql://neon",
        "PHARMA_RETRIEVAL__PREFETCH_K": "7",  # owned by settings.yaml
        "CRON_SECRET": "c" * 32,
        "API_PROXY_SECRET": "p" * 32,
        "THEME_COOKIE_SECRET": "t",
        "KAGGLE_ACC1_API_TOKEN": "never-sent",
        "WEB_PORT": "8080",
    }

    backend = sync_env.select(env, "backend")
    frontend = sync_env.select(env, "frontend")

    assert set(backend) == {"PHARMA_POSTGRES__DSN", "CRON_SECRET"}
    assert set(frontend) == {"API_PROXY_SECRET", "THEME_COOKIE_SECRET"}


def test_reports_yaml_owned_variables_still_set_on_vercel() -> None:
    sync_env = _load()
    owned = sync_env.yaml_owned_variables()
    assert "PHARMA_RETRIEVAL__PREFETCH_K" in owned
    assert "PHARMA_BUDGET__MAX_TOKENS" in owned
    assert "PHARMA_POSTGRES__DSN" not in owned


def test_removed_settings_are_listed_as_unmanaged_and_not_pushed() -> None:
    sync_env = _load()
    env = {
        "PHARMA_POSTGRES__DSN": "postgresql://neon",
        "PHARMA_LLM__ROLES__ANSWER__MODEL": "big",
        "PHARMA_RETRIEVAL__MODE": "bm25",  # removed: hybrid is the only retrieval
        "PHARMA_LLM__ROLES__GUARDRAIL__PROVIDER": "systemone",  # removed with SystemOne
        "PHARMA_LLM__ROLES__AGENT__MODEL": "react",  # removed role
        "CRON_SECRET": "c" * 32,
    }

    assert sync_env.unmanaged_variables(env) == [
        "PHARMA_LLM__ROLES__AGENT__MODEL",
        "PHARMA_LLM__ROLES__GUARDRAIL__PROVIDER",
        "PHARMA_RETRIEVAL__MODE",
    ]
    assert set(sync_env.select(env, "backend")) == {
        "PHARMA_POSTGRES__DSN",
        "PHARMA_LLM__ROLES__ANSWER__MODEL",
        "CRON_SECRET",
    }


def test_each_target_redeploys_its_own_deployment() -> None:
    sync_env = _load()
    assert sync_env.production_url("backend") == "https://vipharmind-api.vercel.app"
    assert sync_env.production_url("frontend") == "https://vipharmind.vercel.app"


def test_frontend_without_a_vercel_link_asks_for_project_or_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync_env = _load()
    monkeypatch.setattr(sync_env, "ROOT", tmp_path)

    with pytest.raises(SystemExit, match="vercel link"):
        sync_env.project_of("frontend")


def test_frontend_sync_stops_when_a_variable_is_missing() -> None:
    sync_env = _load()
    env = {"API_INTERNAL_URL": "https://api", "PUBLIC_SITE_URL": "https://site"}

    with pytest.raises(SystemExit, match="API_PROXY_SECRET, THEME_COOKIE_SECRET"):
        sync_env.require_frontend_variables(sync_env.select(env, "frontend"))


def test_read_env_ignores_inline_comments_and_keeps_quotes_inside_values(
    tmp_path: Path,
) -> None:
    sync_env = _load()
    env_file = tmp_path / ".env.production"
    env_file.write_text("CRON_SECRET=abc  # prod\nexport KEY='it\"s'\n")

    assert sync_env.read_env(env_file) == {"CRON_SECRET": "abc", "KEY": 'it"s'}


def test_frontend_sync_stops_on_an_empty_secret() -> None:
    sync_env = _load()
    variables = {
        "API_INTERNAL_URL": "https://api",
        "PUBLIC_SITE_URL": "https://site",
        "API_PROXY_SECRET": "",
        "THEME_COOKIE_SECRET": "x",
    }

    with pytest.raises(SystemExit, match="API_PROXY_SECRET"):
        sync_env.require_frontend_variables(variables)


def test_read_env_keeps_dollar_braces_in_secrets(tmp_path: Path) -> None:
    sync_env = _load()
    env_file = tmp_path / ".env.production"
    env_file.write_text("JWT=pa${HOME}ss\nEMPTY=\n")

    assert sync_env.read_env(env_file) == {"JWT": "pa${HOME}ss"}
