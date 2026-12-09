"""Judge on the user's Claude Code login (`claude -p`), with no tools and no memory."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time

from pharma_lab.agents.judge.port import JudgeCall, JudgeError

CLAUDE_TIMEOUT_SECONDS = 300.0
# A long-lived token from `claude setup-token`; without it `claude` uses its own login.
OAUTH_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"


class ClaudeCodeJudge:
    """Runs `claude -p --output-format json` once per call.

    Each call starts in a fresh empty directory with every tool off, no slash commands and
    no saved session, so the model sees the prompt and nothing else.
    """

    def __init__(
        self,
        model: str | None = None,
        *,
        executable: str = "claude",
        timeout_seconds: float = CLAUDE_TIMEOUT_SECONDS,
        oauth_token: str | None = None,
    ) -> None:
        self._model = model
        self._oauth_token = oauth_token
        self._executable = executable
        self._timeout = timeout_seconds

    def _environment(self) -> dict[str, str]:
        """The child's environment; the token goes here, never into the command line."""
        environment = dict(os.environ)
        if self._oauth_token:
            environment[OAUTH_TOKEN_ENV] = self._oauth_token
        return environment

    def _command(self, schema: dict) -> list[str]:
        command = [
            self._executable,
            "-p",
            "--output-format",
            "json",
            "--tools",
            "",
            "--no-session-persistence",
            "--disable-slash-commands",
            # Only the (empty) project settings: no user CLAUDE.md, memory, hooks or MCP servers.
            "--setting-sources",
            "project",
            "--strict-mcp-config",
            "--json-schema",
            json.dumps(schema),
        ]
        if self._model:
            command += ["--model", self._model]
        return command

    async def complete(self, prompt: str, schema: dict) -> JudgeCall:
        """Return the model's JSON text for `prompt`.

        Raises:
            JudgeError: When `claude` is missing, times out, exits with an error, reports
                an error result (for example an expired login) or returns no answer.
        """
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="pharma-judge-") as empty:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self._command(schema),
                    cwd=empty,
                    env=self._environment(),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except OSError as error:
                raise JudgeError(f"cannot run {self._executable}: {error}") from error
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(prompt.encode()), self._timeout
                )
            except TimeoutError as error:
                await _stop(process)
                raise JudgeError(
                    f"claude did not answer in {self._timeout:.0f} s"
                ) from error
            except asyncio.CancelledError:
                await _stop(process)
                raise
        seconds = time.monotonic() - started
        return self._parse(
            stdout.decode(), stderr.decode(), process.returncode, seconds
        )

    def _parse(
        self, stdout: str, stderr: str, returncode: int | None, seconds: float
    ) -> JudgeCall:
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as error:
            raise JudgeError(
                f"claude exited {returncode} without JSON: {stderr.strip()[:300]}"
            ) from error
        if not isinstance(payload, dict):
            raise JudgeError("claude returned JSON that is not an object")
        if payload.get("is_error") or returncode:
            raise JudgeError(f"claude failed: {str(payload.get('result'))[:300]}")
        structured = payload.get("structured_output")
        text = (
            json.dumps(structured, ensure_ascii=False)
            if isinstance(structured, dict)
            else payload.get("result")
        )
        if not isinstance(text, str) or not text.strip():
            raise JudgeError("claude returned no answer")
        usage = payload.get("usage") or {}
        thinking = (usage.get("output_tokens_details") or {}).get("thinking_tokens", 0)
        return JudgeCall(
            text=text,
            input_tokens=_count(usage, "input_tokens")
            + _count(usage, "cache_creation_input_tokens")
            + _count(usage, "cache_read_input_tokens"),
            output_tokens=_count(usage, "output_tokens"),
            reasoning_tokens=thinking if isinstance(thinking, int) else 0,
            cost_usd=float(payload.get("total_cost_usd") or 0.0),
            seconds=seconds,
            model=self._model_of(payload),
        )

    def _model_of(self, payload: dict) -> str:
        used = payload.get("modelUsage")
        if isinstance(used, dict) and used:
            return str(next(iter(used)))
        return self._model or "claude-code"


async def _stop(process: asyncio.subprocess.Process) -> None:
    """Kill a `claude` child that is still running and reap it."""
    if process.returncode is None:
        process.kill()
    await process.wait()


def _count(usage: dict, key: str) -> int:
    value = usage.get(key, 0)
    return value if isinstance(value, int) else 0
