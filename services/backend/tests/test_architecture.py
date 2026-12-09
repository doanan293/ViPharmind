"""Design rules lint-imports cannot see (docs/engineering-guide.md, "Backend rules").

- Every application feature exposes its use cases on a class whose dependencies come in
  through the constructor (no use case written as free functions over global objects).
- No module-level state in domain, application or infra: a module-level value is a
  named constant (UPPER_CASE), a type alias, a logger or `__all__`, never a lowercase global
  built by a call or a mutable literal (clients, caches, registries).
"""

import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "pharma_agent"
STATE_FREE_LAYERS = ("domain", "application", "infra")
# Module-level calls allowed under a lowercase name: they hold no mutable state.
STATELESS_FACTORIES = frozenset({"logging.getLogger", "getLogger"})
# A constant name does not excuse a client, engine, pool or cache built at import time.
STATEFUL_BUILDERS = re.compile(
    r"(Client|Engine|Session|Pool|Connection|Cache|Registry)$|create_\w*engine$|^(dict|list|set)$"
)


def _features() -> list[Path]:
    root = PACKAGE / "application"
    return sorted(
        p for p in root.iterdir() if p.is_dir() and (p / "__init__.py").exists()
    )


def _injected_classes(feature: Path) -> list[str]:
    """Public classes in the feature whose __init__ takes at least one dependency."""
    found: list[str] = []
    for module in feature.rglob("*.py"):
        for node in ast.parse(module.read_text()).body:
            if not isinstance(node, ast.ClassDef) or node.name.startswith("_"):
                continue
            found.extend(
                f"{module.name}:{node.name}"
                for item in node.body
                if isinstance(item, ast.FunctionDef)
                and item.name == "__init__"
                and len(item.args.args) + len(item.args.kwonlyargs) > 1
            )
    return found


def test_every_application_feature_has_a_use_case_class_with_injected_dependencies() -> (
    None
):
    missing = [f.name for f in _features() if not _injected_classes(f)]
    assert missing == []


def _module_state(module: Path, root: Path = PACKAGE) -> list[str]:
    """Lowercase module-level names bound to a call result or a mutable literal."""
    bad = []
    for node in ast.parse(module.read_text()).body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        if names and all(n.isupper() for n in names):
            if isinstance(value, ast.Call) and STATEFUL_BUILDERS.search(
                ast.unparse(value.func)
            ):
                bad.append(
                    f"{module.relative_to(root)}:{node.lineno} {', '.join(names)}"
                )
            continue
        if not names or all(n.startswith("__") for n in names):
            continue
        if any(
            n[:1].isupper() for n in names
        ):  # type aliases (`UserId = Annotated[...]`)
            continue
        built = (
            isinstance(value, ast.Call)
            and ast.unparse(value.func) not in STATELESS_FACTORIES
        )
        mutable = isinstance(value, (ast.List, ast.Dict, ast.Set))
        if built or mutable:
            bad.append(f"{module.relative_to(root)}:{node.lineno} {', '.join(names)}")
    return bad


def test_no_module_level_state_in_domain_application_or_infra() -> None:
    found = [
        entry
        for layer in STATE_FREE_LAYERS
        for module in sorted((PACKAGE / layer).rglob("*.py"))
        if "migrations" not in module.parts
        for entry in _module_state(module)
    ]
    assert found == []


def test_module_state_check_catches_globals(tmp_path: Path) -> None:
    module = tmp_path / "probe.py"
    module.write_text(
        "import logging\n"
        "from openai import OpenAI\n"
        "logger = logging.getLogger(__name__)\n"
        "LIMIT = 5\n"
        "ROLES = {'owner': 2}\n"
        "client = OpenAI()\n"
        "cache = {}\n"
    )
    found = _module_state(module, root=tmp_path)
    assert [entry.split(" ")[1] for entry in found] == ["client", "cache"]


def test_module_state_check_catches_clients_hidden_behind_an_upper_case_name(
    tmp_path: Path,
) -> None:
    module = tmp_path / "probe.py"
    module.write_text(
        "import httpx\n"
        "from sqlalchemy import create_engine\n"
        "PATTERN = frozenset({'a'})\n"
        "CLIENT = httpx.AsyncClient()\n"
        "ENGINE = create_engine('sqlite://')\n"
        "SESSION_CACHE = dict()\n"
    )
    found = _module_state(module, root=tmp_path)
    assert [entry.split(" ")[1] for entry in found] == [
        "CLIENT",
        "ENGINE",
        "SESSION_CACHE",
    ]


def test_no_react_modules() -> None:
    for module in (
        "application/chat/react_graph.py",
        "application/chat/react_agent.py",
        "domain/agent/react.py",
        "infra/llm/agent_model.py",
    ):
        assert not (PACKAGE / module).exists(), module
    pyproject = (PACKAGE.parents[1] / "pyproject.toml").read_text()
    assert "langchain-openai" not in pyproject


def test_no_systemone() -> None:
    assert not (PACKAGE / "infra/llm/systemone_adapter.py").exists()
    assert not (PACKAGE / "domain/llm/decision.py").exists()
    pyproject = (PACKAGE.parents[1] / "pyproject.toml").read_text()
    assert "typesafe" not in pyproject


# A psycopg connection opened by hand bypasses the engine's pool, its size and its timeouts.
DIRECT_CONNECTION = re.compile(r"\b(psycopg|AsyncConnection|Connection)\.connect\(")


def test_no_postgres_connection_is_opened_outside_the_pool() -> None:
    offenders = sorted(
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob("*.py")
        if DIRECT_CONNECTION.search(path.read_text())
    )
    assert offenders == []
