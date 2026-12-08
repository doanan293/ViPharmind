"""Every rule in docs/engineering-guide.md names the check that enforces it.

A rule with no check is a wish. Each bullet and table row under the guide's sections ends
with a bracketed list of checks, and a check that names a test points at a test that exists.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "engineering-guide.md"
# Tools and gates; `ruff <code>` names the rule too. `review` means a person decides.
TOOLS = {
    "import-linter",
    "pyrefly",
    "biome",
    "tsc",
    "gitleaks",
    "CI coverage",
    "CI",
    "review",
}
TOOL_WITH_CODE = re.compile(r"ruff [A-Z]+\d*")
TEST_NAME = re.compile(r"(test_\w+|[\w-]+\.test)")
TRAILING_CHECKS = re.compile(r"\[([^\]]+)\]\s*\|?\s*$")


def _rules() -> list[str]:
    """Each bullet (with its continuation lines) and each table body row of the guide."""
    rules: list[str] = []
    in_code = False
    current: str | None = None
    for line in GUIDE.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if line.startswith("- "):
            current = line
            rules.append(line)
        elif line.startswith("  ") and current is not None and line.strip():
            rules[-1] += f" {line.strip()}"
        elif line.startswith("|") and not re.match(r"^\|[-| ]+\|$", line):
            current = None
            rules.append(line)
        else:
            current = None
    # The header row of each table names columns, not a rule.
    return [rule for rule in rules if not rule.startswith("| Layer")]


def _tokens(rule: str) -> list[str]:
    match = TRAILING_CHECKS.search(rule)
    assert match is not None, f"no bracketed check at the end of: {rule}"
    return [token.strip() for token in match.group(1).split(",")]


def _test_exists(name: str) -> bool:
    stem = name.removesuffix(".test")
    patterns = (f"{name}.py", f"{stem}.test.ts", f"{stem}.test.tsx")
    ignored = {"node_modules", ".venv", ".git"}
    return any(
        not ignored.intersection(path.parts)
        for pattern in patterns
        for path in ROOT.rglob(pattern)
    )


def test_every_guide_rule_names_its_check() -> None:
    rules = _rules()
    assert len(rules) > 20
    for rule in rules:
        for token in _tokens(rule):
            known = token in TOOLS or TOOL_WITH_CODE.fullmatch(token)
            is_test = TEST_NAME.fullmatch(token) and _test_exists(token)
            assert known or is_test, f"unknown check [{token}] in: {rule}"


def test_agents_file_stays_short() -> None:
    lines = len((ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines())
    guide = len(GUIDE.read_text(encoding="utf-8").splitlines())
    assert lines + guide <= 172
