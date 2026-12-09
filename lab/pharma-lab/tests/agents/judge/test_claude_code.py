import json
import os
import stat
from pathlib import Path

import pytest

from pharma_lab.agents.judge.claude_code import ClaudeCodeJudge
from pharma_lab.agents.judge.port import JudgeError

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}

# Stands in for `claude`: records how it was started, then prints the reply it was given.
FAKE_CLAUDE = """#!{python}
import json, os, sys
record = {{
    "token": os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "files": os.listdir("."),
    "stdin": sys.stdin.read(),
}}
open(os.environ["FAKE_CLAUDE_LOG"], "w").write(json.dumps(record))
sys.stdout.write(os.environ["FAKE_CLAUDE_REPLY"])
sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
"""

REPLY = {
    "type": "result",
    "is_error": False,
    "result": '{"ok": true}',
    "total_cost_usd": 0.0123,
    "usage": {
        "input_tokens": 10,
        "cache_creation_input_tokens": 5,
        "cache_read_input_tokens": 100,
        "output_tokens": 7,
        "output_tokens_details": {"thinking_tokens": 3},
    },
    "modelUsage": {"claude-opus-5-5": {}},
}


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import sys

    script = tmp_path / "claude"
    script.write_text(FAKE_CLAUDE.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "log.json"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", json.dumps(REPLY))
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return log


async def test_claude_code_judge_parses_tokens_and_cost(claude: Path) -> None:
    call = await ClaudeCodeJudge().complete("chấm câu này", SCHEMA)

    assert call.text == '{"ok": true}'
    assert (call.input_tokens, call.output_tokens, call.reasoning_tokens) == (
        115,
        7,
        3,
    )
    assert call.cost_usd == pytest.approx(0.0123)
    assert call.model == "claude-opus-5-5"
    assert call.seconds >= 0
    assert json.loads(claude.read_text())["stdin"] == "chấm câu này"


async def test_claude_code_judge_prefers_the_structured_output(
    claude: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reply = {**REPLY, "result": "", "structured_output": {"ok": False}}
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", json.dumps(reply))

    call = await ClaudeCodeJudge().complete("p", SCHEMA)

    assert json.loads(call.text) == {"ok": False}


async def test_claude_code_judge_runs_in_empty_dir_without_tools(
    claude: Path,
) -> None:
    await ClaudeCodeJudge(model="claude-opus-5-5").complete("p", SCHEMA)

    record = json.loads(claude.read_text())
    argv = record["argv"]
    assert record["files"] == []
    assert Path(record["cwd"]) != Path.cwd()
    assert argv[argv.index("--tools") + 1] == ""
    assert "--no-session-persistence" in argv
    assert "--disable-slash-commands" in argv
    assert argv[argv.index("--output-format") + 1] == "json"
    assert json.loads(argv[argv.index("--json-schema") + 1]) == SCHEMA
    assert argv[argv.index("--model") + 1] == "claude-opus-5-5"


async def test_claude_code_judge_failure_is_error_not_zero_score(
    claude: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed = {**REPLY, "is_error": True, "result": "OAuth session expired"}
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", json.dumps(failed))
    with pytest.raises(JudgeError, match="OAuth session expired"):
        await ClaudeCodeJudge().complete("p", SCHEMA)

    monkeypatch.setenv("FAKE_CLAUDE_REPLY", "not json")
    with pytest.raises(JudgeError, match="without JSON"):
        await ClaudeCodeJudge().complete("p", SCHEMA)

    monkeypatch.setenv("FAKE_CLAUDE_REPLY", json.dumps({**REPLY, "result": ""}))
    with pytest.raises(JudgeError, match="no answer"):
        await ClaudeCodeJudge().complete("p", SCHEMA)


async def test_a_missing_claude_executable_is_a_judge_error() -> None:
    with pytest.raises(JudgeError, match="cannot run"):
        await ClaudeCodeJudge(executable="/nonexistent/claude").complete("p", SCHEMA)


async def test_the_oauth_token_reaches_claude_through_the_environment_only(
    claude: Path,
) -> None:
    await ClaudeCodeJudge(oauth_token="sk-test-token").complete("p", SCHEMA)

    record = json.loads(claude.read_text())
    assert record["token"] == "sk-test-token"
    assert "sk-test-token" not in " ".join(record["argv"])


async def test_claude_runs_without_user_settings_or_mcp_servers(claude: Path) -> None:
    await ClaudeCodeJudge().complete("p", SCHEMA)

    argv = json.loads(claude.read_text())["argv"]
    assert argv[argv.index("--setting-sources") + 1] == "project"
    assert "--strict-mcp-config" in argv
