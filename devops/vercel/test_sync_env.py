"""`sync_env.select` pushes the right variables to each Vercel project."""

import importlib.util
from pathlib import Path
from types import ModuleType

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


def test_each_target_redeploys_its_own_deployment() -> None:
    sync_env = _load()
    assert sync_env.production_url("backend") == "https://vipharmind-api.vercel.app"
    assert sync_env.production_url("frontend") == "https://vipharmind.vercel.app"
