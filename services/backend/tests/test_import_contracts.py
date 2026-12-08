"""The import-linter contracts in pyproject.toml cover what the architecture spec requires."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPLICATION = ROOT / "src" / "pharma_agent" / "application"


def _contract_modules(name: str, key: str) -> list[str]:
    """The module list `key` of the import-linter contract called `name`."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    contracts = config["tool"]["importlinter"]["contracts"]
    contract = next(contract for contract in contracts if contract["name"] == name)
    return list(contract[key])


def test_domain_forbids_every_framework_the_spec_names() -> None:
    forbidden = set(_contract_modules("domain is framework-free", "forbidden_modules"))
    assert {"langchain", "fastembed"} <= forbidden


def test_application_forbids_every_transport_the_spec_names() -> None:
    forbidden = _contract_modules(
        "application reaches databases, SDKs and transports only through domain ports",
        "forbidden_modules",
    )
    assert "uvicorn" in forbidden


def test_every_application_feature_is_in_the_independence_contract() -> None:
    features = sorted(
        f"pharma_agent.application.{path.parent.name}"
        for path in APPLICATION.glob("*/__init__.py")
    )
    assert features
    modules = _contract_modules("application features are independent", "modules")
    assert sorted(modules) == features


def test_layers_contract_matches_the_template() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    contracts = config["tool"]["importlinter"]["contracts"]
    layers = next(c for c in contracts if c["type"] == "layers")
    assert layers["layers"] == [
        "pharma_agent.main",
        "pharma_agent.api",
        "pharma_agent.application | pharma_agent.infra",
        "pharma_agent.domain",
        "pharma_agent.shared",
    ]


def test_no_contract_ignores_imports() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    contracts = config["tool"]["importlinter"]["contracts"]
    assert not [c["name"] for c in contracts if "ignore_imports" in c]


def test_every_api_module_outside_composition_is_in_the_contract() -> None:
    api = ROOT / "src" / "pharma_agent" / "api"
    expected = sorted(
        f"pharma_agent.api.{path.stem if path.is_file() else path.name}"
        for path in api.iterdir()
        if path.name not in {"composition", "__init__.py", "__pycache__"}
    )
    modules = _contract_modules(
        "api reaches infra and domain only through api.composition", "source_modules"
    )
    assert sorted(modules) == expected


FRAMEWORKS = {
    "alembic",
    "fastapi",
    "fastapi_users",
    "fastembed",
    "httpx",
    "langchain",
    "langchain_core",
    "langchain_openai",
    "langfuse",
    "langgraph",
    "openai",
    "psycopg",
    "pydantic_settings",
    "qdrant_client",
    "sqlalchemy",
    "starlette",
    "typesafe_sdk",
    "uvicorn",
}


def test_domain_forbids_every_driver_and_framework_the_package_depends_on() -> None:
    forbidden = set(_contract_modules("domain is framework-free", "forbidden_modules"))
    assert forbidden >= FRAMEWORKS


def test_shared_imports_no_driver_or_framework_but_pydantic_settings() -> None:
    forbidden = set(_contract_modules("shared stays light", "forbidden_modules"))
    assert FRAMEWORKS - {"pydantic_settings"} <= forbidden
