# Judge spike: Claude Code backend (not run)

Status on 2026-12-09: **not run.** `claude -p` answered `Failed to authenticate: OAuth
session expired and could not be refreshed`, so no call was made on the golden items.
The backend returns that as a `JudgeError`, never as a score of 0.

To run the spike:

1. Give the judge a token: run `claude setup-token` and put the result in the root `.env` as
   `CLAUDE_CODE_OAUTH_TOKEN=...` (or export it); `e2e judge --judge-backend claude-code` passes it to
   `claude` through the environment, never on the command line. Without it `claude` uses its own
   login (`! claude`, then `/login`).
2. Judge 50 golden items on one configuration:

   ```bash
   cd lab/pharma-lab
   uv run pharma-lab e2e judge --run <run> --config full --judge-backend claude-code \
     --judge-model claude-opus-5-5 --concurrency 2 --category answerable
   ```

3. Fill in the table below from `judge.json` and the judgments file, then decide with the
   owner whether to judge the whole matrix or part of it.

| Measure | Value |
|---|---|
| Calls | |
| Input / output / reasoning tokens | |
| Cost reported by Claude Code (USD) | |
| Seconds per call (median) | |
| Subscription limit hit | |
| Agreement with the pharmacist labels | |

The v1 judge prompts are still the ones in use; the v2 prompt rewrite (see
`docs/prompting-instruction.md` at the repository root) waits for this spike so it can be checked against data.
