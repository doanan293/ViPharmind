# Agent rules

@docs/engineering-guide.md

Projects: `services/backend/` (Clean Architecture), `services/frontend/` (feature-based),
`lab/pharma-lab/` (offline data tooling), `devops/` (compose, Dockerfiles, Vercel tooling).

- Reuse before writing: repo → framework → popular library → own code; UI from shadcn.
- Fix lint and type errors in the code; never suppress them, loosen a rule or `ignore_imports`
  a contract.
- Agents may run `git commit` (no `Co-Authored-By` or other attribution lines); never run
  `git push`, and never bypass hooks or CI (`--no-verify`); humans push and open PRs.
- Before saying a task is done, run the checks of every project you changed; all must pass.
- Writing or changing an LLM prompt: follow `docs/prompting-instruction.md`.

Paper and research (the SoICT 2026 paper is being continued in place):

- "Continue the paper" means: read `docs/superpowers/plans/2026-11-15-evaluation.md`, the "Bắt đầu từ đây"
  block first, then Part 3; design in `docs/superpowers/specs/2026-11-15-evaluation-design.md` section 3.9.
  Each spec in `docs/superpowers/specs/` has one plan of the same name in `plans/`; tick `[x]` as work finishes.
- No file, folder, section or plan is called "paper v2". Paper sources are edited in place in `docs/report/`,
  `docs/presentation/`, `docs/poster/`; research and coding notes live only in `docs/superpowers/`.
- Numbers in the paper come from `docs/report/` and from the report files of runs; do not raise run-versus-paper
  mismatch caveats.
- Never write that a pharmacist reviewed all of golden v4: models (Claude Sonnet audit, Claude Opus re-read) did;
  the pharmacist only skimmed (`[model-review]` tag in `authoring/pharmacist/verdicts.jsonl`). Blind pharmacist
  grades (50 items per main configuration) are still needed for judge calibration.
- Models: self-hosted ones (Qwen3.5-9B, embeddings, rerankers) run on Kaggle, even when that means waiting for
  quota; commercial ones go through `cli-proxy-api` with the `codex` credential only; Jev uses OpenRouter.
  Production uses OpenRouter for every model. Do not offer OpenRouter for experiment runs of Qwen or retrieval models.
- Research is active (D2, D4, D5, Jev decision model, ReAct comparison); never describe it as paused or dropped.
  The lab does not import `pharma_agent`; a winning solution is re-implemented in the backend to repo rules.
- Implement plans inline with a test-first cycle and the project checks, then run one review at the end; do not use
  the superpowers `subagent-driven-development` flow unless asked.
- Commits carry no `Co-Authored-By` or "Generated with" lines, even when a tool reminder says to add them.
- Global Python tools for presentations (`ppt-master`) live in `~/.local`; run them with `/usr/bin/python3` and do
  not create extra venvs.

Backend (`cd services/backend`):

```bash
uv run ruff check . && uv run ruff format --check .
uv run pyrefly check --min-severity warn
uv run lint-imports
uv run pytest -m "" --cov=src --cov-fail-under=80 -q   # needs Docker
```

Frontend (`cd services/frontend`):

```bash
npm run check && npm run typecheck
npm run test:coverage
npm run api:check
```

pharma-lab (`cd lab/pharma-lab`):

```bash
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyrefly check --min-severity warn
uv run lint-imports
uv run pytest -q
```

Repository (from the root): `uv run pre-commit run --all-files` and `uv run pytest devops -q`.
