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
