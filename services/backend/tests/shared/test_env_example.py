"""The root `.env.example` documents only what the environment owns."""

import re
from pathlib import Path

from pydantic import BaseModel

from pharma_agent.shared.settings import LlmEndpoint, Settings
from tests.shared.test_settings_sources import YAML_OWNED

EXAMPLE = Path(__file__).resolve().parents[4] / ".env.example"
NAME = re.compile(r"^#?\s*(PHARMA_[A-Z0-9_]+)=", re.MULTILINE)
SECTION_RULE = "# " + "=" * 20


def _backend_names() -> list[str]:
    """PHARMA_* names (commented or not) in the file's backend section."""
    sections = EXAMPLE.read_text(encoding="utf-8").split(SECTION_RULE)
    backend = next(
        section for section in sections if section.lstrip(" =").startswith("backend")
    )
    return NAME.findall(backend)


def _is_owned_by_yaml(path: str) -> bool:
    return any(path == owned or path.startswith(f"{owned}.") for owned in YAML_OWNED)


def _resolves(model: type[BaseModel], parts: list[str]) -> str | None:
    """The dotted path of `parts` when they name a field, descending into models."""
    field = model.model_fields.get(parts[0])
    if field is None:
        return None
    annotation = field.annotation
    if len(parts) == 1:
        return parts[0]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        rest = _resolves(annotation, parts[1:])
        return None if rest is None else f"{parts[0]}.{rest}"
    return None


def _field_path(name: str) -> str | None:
    parts = name.removeprefix("PHARMA_").lower().split("__")
    if parts[:2] == ["llm", "roles"] and len(parts) == 4:
        # PHARMA_LLM__ROLES__<ROLE>__<field>: a role override is an LlmEndpoint.
        return f"llm.roles.{parts[3]}" if parts[3] in LlmEndpoint.model_fields else None
    return _resolves(Settings, parts)


def test_example_names_are_settings_fields() -> None:
    names = _backend_names()
    assert names
    assert [name for name in names if _field_path(name) is None] == []


def test_example_lists_no_field_owned_by_settings_yaml() -> None:
    names = _backend_names()
    owned = [
        name
        for name in names
        if _is_owned_by_yaml(_field_path(name) or "no-such-field")
    ]
    assert owned == []


def _secret_paths(model: type[BaseModel], prefix: str = "") -> list[str]:
    """Dotted paths of every SecretStr field, descending into nested models."""
    paths: list[str] = []
    for name, field in model.model_fields.items():
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            paths.extend(_secret_paths(annotation, f"{prefix}{name}."))
        elif "SecretStr" in str(annotation):
            paths.append(f"{prefix}{name}")
    return paths


def test_example_lists_every_secret_field() -> None:
    listed = {_field_path(name) for name in _backend_names()}
    # CRON_SECRET is the one setting Vercel Cron fixes without the PHARMA_ prefix.
    if re.search(r"^#?\s*CRON_SECRET=", EXAMPLE.read_text(encoding="utf-8"), re.M):
        listed.add("cron_secret")
    secrets = _secret_paths(Settings)
    assert secrets
    assert [path for path in secrets if path not in listed] == []
