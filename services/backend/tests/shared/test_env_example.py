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
