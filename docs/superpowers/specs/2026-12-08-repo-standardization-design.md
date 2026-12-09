> Phần về ranh giới lab và backend được thay bởi 2026-12-09-lab-production-split-design.md.

# Repository standardization (design)

Owner request, 2026-12-08. Decided in conversation; *(my call)* marks decisions made while writing
this up for the owner to check; *(builder's call)* is left to whoever plans and builds it.

## Intent

ViPharmind is its own product and paper repository, but it still carries leftovers of an
unrelated research topic, a layering that reads as "api must go through infrastructure", an
operations CLI inside the production package, Docker/compose files scattered at the root,
one undifferentiated `.env` for every kind of setting, and frontend lint rules strict enough
that shadcn components were rewritten to pass them. Bring the repository to the shape of the
owner's `~/personal/resource/uv-monorepo-template`, with Clean Architecture done properly in
the backend and every rule in `AGENTS.md` / `docs/engineering-guide.md` short, correct and,
wherever a tool can check it, checked by a tool.

Work on the current paper continues: paper sources are edited in place (`docs/report/`,
`docs/presentation/`, `docs/poster/`). Coding and research documents live only in
`docs/superpowers/specs/` and `docs/superpowers/plans/`. The old second-paper name (folder
`paper-v*`, "paper v*" in prose) is retired and must not appear anywhere in the repository.

## Goals

1. Remove leftovers of the other research topic from `docs/`.
2. Layout like the template: production services under `services/`, the lab apart, all
   Docker and compose files under `devops/`.
3. Backend in Clean Architecture as in the template (inward dependencies, ports in `domain`,
   `infra` only depends on `domain`, wiring at the entry point), enforced by import-linter
   and tests.
4. No CLI in the backend package: operations become scripts.
5. Settings split by purpose: `.env` for secrets and per-deployment values, a committed
   `settings.yaml` for behaviour and tuning.
6. Frontend: shadcn components back to the community version; lint rules at a level normal
   for a React app.
7. `AGENTS.md` and `docs/engineering-guide.md` rewritten short; each rule names the check
   that enforces it (lint, type check, import-linter, test, CI) or says it is review-only.

## Non-goals

- Re-merging frontend components that were split to fit the old 60-line limit (only when a
  file is touched anyway).
- Tightening or restructuring `pharma-lab` beyond its move and the imports it needs; the lab
  keeps its loose rules and its own CLI.
- Changing behaviour visible to users or API contracts (`/api/v1/...`, problem+json codes).
- Rewriting historical specs and plans in `docs/superpowers/` to new paths.

## Anti-goals (a failure even if it works)

- Loosening a backend contract, adding `ignore_imports`, `# noqa`, `# type: ignore` or a
  disabled rule to get green.
- A rule in the guide that no tool checks and that is not marked review-only.
- Losing paper sources (`docs/report/`, `docs/poster/`, `docs/presentation/`), research
  content that code, specs or the paper still rely on, or `pharma-lab/data`.
- Breaking the Vercel deployments without telling the owner which setting to change.
- The lab measuring a differently wired agent than production (the lab evaluates the
  production agent).

## Constraints

- uv workspace with one root `uv.lock`; Python 3.12; Node frontend (React Router 8, Biome,
  Vitest, orval).
- Backend and frontend deploy on Vercel from their Root Directory (today `backend`,
  `frontend`); the backend function entry is `src/pharma_agent/api/asgi.py`
  (`backend/vercel.json`, `[tool.vercel]`). Moving directories requires the owner to change
  Root Directory in both Vercel projects; the PR says so in its first lines.
- `pharma-lab data push` archives what the root `.gitignore` ignores under `pharma-lab/data`
  (579 MB, ignored): the data rules must be rewritten exactly for the new path, and the data
  moved with `git mv`/`mv`, not regenerated.
- The lab imports the backend package (`pharma_agent.domain`, settings, the composition
  module, LLM adapters, `application.chat`).
- Owner memory: no `Co-Authored-By` lines in commits or PRs.

## Approaches considered

**Where the wiring (composition root) lives**

- A. One shared wiring package (`bootstrap/`) used by the API, scripts and the lab. Rejected:
  not a standard name, and Mark Seemann (who named "Composition Root") places one root per
  application, at its entry point, and advises against reusing a root across applications.
- B. Template as written: wiring in `api/` for the API; each script and the lab wire what they
  need at their own entry point. **Chosen.** Matches the template and the literature; scripts
  need one or two services, so duplication is a few lines. Risk: the lab wiring drifts from
  production; mitigated by a lab test (see Lab).
- C. Wiring kept in `infrastructure` with a corrected diagram only. Rejected: `infra` would
  still import `application`; the owner asked for real Clean Architecture.

**How the work lands**

- A. One PR per step, merged in order. First chosen so the paper work could land between
  steps; that reason is gone (no separate paper track), and the Vercel changes would come at
  two different merges.
- B. One branch, one PR, one or more commits per stage, every stage green before the next.
  **Chosen** *(owner's decision, 2026-12-08)*: one review and one deploy switch; commits per
  stage keep the history bisectable and the review readable commit by commit.

## Target layout

```
AGENTS.md  CLAUDE.md  README.md  pyproject.toml  ruff.toml  uv.lock  .pre-commit-config.yaml
services/
  backend/      (was backend/)    uv member; package pharma_agent
  frontend/     (was frontend/)   npm project
lab/
  pharma-lab/   (was pharma-lab/) uv member; package pharma_lab; data/ stays inside
    demo/       demo_stack.sh, demo_video.py (was scripts/demo-stack.sh, scripts/demo-video.py);
                the demo-video test moves to pharma-lab tests/demo/
    tools/      phase_d_tables.py (from the retired research notes)
devops/
  compose/      compose.yaml, compose.demo.yaml, compose.llm-proxy.yaml,
                compose.local-models.yaml (read the root .env)
  docker/       backend.Dockerfile, frontend.Dockerfile (+ .dockerignore each)
  fetch-models.sh  (was scripts/fetch-models.sh: GGUF files for compose.local-models.yaml)
  cli-proxy-api/  nginx/  vercel/  history/   (unchanged)
  README.md     how to run the stack locally and the production runbook (see Docs)
docs/
  engineering-guide.md  report/  poster/  presentation/  superpowers/{specs,plans}/
```

- Root `pyproject.toml`: `members = ["services/backend", "lab/pharma-lab"]`.
- Compose files are run from the repo root with `-f devops/compose/compose.yaml` (or
  `--project-directory .`) *(builder's call which, keep one form everywhere)*; build contexts
  and `env_file` paths updated.
- `scripts/` names only runtime operations of a service (`services/backend/scripts/`): the
  root `scripts/` is removed. Demo tooling is not runtime, so it goes to the lab
  *(owner's decision)*. The Playwright walkthrough that records the demo
  (`frontend/tests/demo/`, `playwright.demo.config.ts`, `npm run demo`, `demo:video`) stays
  in the frontend as test code: it needs the frontend's Playwright and app *(my call)*.
- Every reference to the old paths is updated: CI path filters and `working-directory`,
  pre-commit `files:`/`entry`, `.gitignore`, Vercel configs, `ruff.toml` `extend`
  (`../../ruff.toml`), Dockerfiles, `README.md`, frontend `api:openapi`, lab path constants.

## Backend: layers

```
api | scripts ──► application ──► domain ◄── infra        shared ◄── every layer
```

Arrows mean "may import". Package `pharma_agent` under `services/backend/src/`:

| Layer | Holds | May import | Check |
|---|---|---|---|
| `shared` | `Settings` and its models, base errors (`ApplicationError` …), shared constants | stdlib, pydantic(-settings) | import-linter: imports no other layer |
| `domain` | entities, rules, **all ports (`Protocol`)**, domain errors; no I/O | `shared`, stdlib, pydantic | import-linter layers + "domain is framework-free" (existing list) |
| `application/<feature>/` | services / use cases, ports via constructor | `domain`, `shared` | import-linter layers, forbidden SDK list (existing), features independent (existing) |
| `infra/<adapter>/` | adapters implementing ports (Postgres, Qdrant, LLM, email, SMS, Langfuse, jobs) | `domain`, `shared`, drivers, SDKs | import-linter: forbidden `application`, `api`; adapters independent *(builder's call: only if the current adapters already satisfy it without new indirection; otherwise leave out and say so)* |
| `api` | routers, schemas, error → HTTP, **wiring** | `application`, `shared`; `infra` only from the wiring modules | import-linter: modules outside the wiring may not import `infra` or `domain` |
| `scripts/` (outside the package, `services/backend/scripts/`) | operations, one file per task, wire what they use | anything | not importable (not a package) |

Changes from today:

- `infrastructure/` → `infra/`.
- Ports currently declared in `application` (`application/tracing.py`: `TraceHandle`,
  `TurnTracer`, `ScoreSink`, `Tracing`; any other `Protocol` found there) move to `domain`.
  A test fails if `application` declares a `Protocol`.
- `infrastructure/settings.py` → `shared/settings.py`; `application/errors.py` base error →
  `shared/errors.py` (feature errors stay in their feature).
- `infrastructure/container.py`, `composition.py`, `*_factory.py`, `maintenance.py` (whatever
  only wires) → `api/composition/` (package). `api/dependencies.py` (renamed from `deps.py`)
  exposes the container to routers via FastAPI `Depends`. Anything in those files that is an
  adapter rather than wiring stays in `infra`.
- Import-linter contracts (no `ignore_imports` anywhere):
  1. layers: `api` > `application` > `domain` > `shared`, with `infra` as an independent
     sibling that may only reach `domain`/`shared`; *(builder's call how to express this in
     import-linter — e.g. a layers contract for `api, application, domain, shared` plus
     forbidden contracts for `infra` → `application`/`api` and `domain`/`application` →
     `infra`)*;
  2. `domain` framework-free (existing);
  3. `application` reaches SDKs only through ports (existing);
  4. `application` features independent (existing);
  5. `api` outside `api.composition` imports neither `infra` nor `domain`;
  6. `shared` imports no other layer.
- **Auth (owner's decision: split properly).** `infrastructure/auth/users.py` (467 lines) mixes
  fastapi-users HTTP pieces with the database. Split it:
  - HTTP side (auth backend, cookie transport and `SESSION_COOKIE_NAME`, auth routers,
    current-user dependency) → `api/auth/`;
  - database side (`UserTable`, the fastapi-users SQLAlchemy user database, password hashing,
    session cleanup, superadmin, client IP if it is not HTTP-only) → `infra/` adapters behind
    `domain` ports where application code uses them;
  - `api/auth/` receives what it needs from `api/composition`; the current-user dependency
    hands routers a `domain` type (the existing account entity or a new one), never `UserTable`;
  - behaviour unchanged: login, registration, OTP, Google OAuth, CSRF and session cookies pass
    the existing auth tests unchanged (tests may change imports only).
  This lands as its own PR (3b) after the rest of the layering (3a).
- `tests/test_architecture.py` keeps its checks (use cases are classes with injected
  dependencies; no module-level state — now in `domain`, `application`, `infra`) and adds: no
  `Protocol` in `application`.

## Backend: no CLI, scripts instead

- Delete `pharma_agent/cli.py` and `[project.scripts] pharma-agent`; drop `typer` if nothing
  else uses it. A test asserts `services/backend/pyproject.toml` has no `[project.scripts]`.
- `pharma_agent/main.py` starts uvicorn from settings (replaces `serve`). Docker `CMD` and
  docs use `uv run python -m pharma_agent.main` *(builder's call on exact invocation)*.
- `migrate` → `uv run alembic upgrade head` (alembic env reads `Settings`).
- `export-openapi` → `services/backend/scripts/export_openapi.py`; frontend `api:openapi`
  calls it.
- `check`, `ask`, `cleanup-sessions`, `superadmin grant|revoke`, `corpus …` → one script each
  under `services/backend/scripts/` (`argparse` from stdlib, or `typer` as a dev dependency
  *(builder's call)*), each taking `--env-file`. The Vercel daily cron already covers session
  cleanup through the API; keep the script only if the runbook needs it.
- Tests for the old CLI (`test_cli.py`, `test_cli_corpus.py`,
  `infrastructure/test_superadmin_cli.py`) become tests of the scripts or of the application
  services they call; coverage must not fall below the gate.
- Scripts are excluded from the coverage gate's `src` but are linted, formatted and
  type-checked like the package.

## Lab

- Moves to `lab/pharma-lab/`; keeps its CLI, its loose ruff rules and its own layers.
- It wires the production agent itself (one wiring module in `pharma_lab`), using
  `pharma_agent` `shared`, `domain`, `application`, `infra` classes; it must not import
  `pharma_agent.api`.
- A lab test builds the agent with the lab wiring and with the backend's `api.composition`
  from the same `Settings`, and asserts they match on what changes measurements: model and
  endpoint per LLM role, retrieval parameters, budget limits, guardrail configuration
  *(builder's call on the exact comparison)*.
- The Kaggle e2e kernel ships only a zip of the backend source root
  (`integrations/kaggle/kernels.py`, `BACKEND_SOURCE_ROOT`) and today runs `migrate` and
  `corpus import` through `pharma_agent.cli` (`e2e/kernel_worker.py`). After the change it runs
  migrations through alembic's Python API against the migrations inside the package, and the
  corpus import through the lab's own wiring of the application service *(my call: scripts
  stay out of the kernel)*. Because `settings.yaml` lives inside the package (below), the
  kernel loads the same YAML as production. If alembic needs `alembic.ini`, the kernel builds
  the config in code or the bundle includes it *(builder's call)*.
- Effective settings for an unchanged environment are identical before and after the settings stage
  (`run_identity.py` derives a run's identity from them); a test loads settings the old way
  and the new way and compares.

## Settings: `.env` vs `settings.yaml`

**One `.env` for the whole repository** *(owner's decision)*. Every project reads the root
`.env` locally; in production each platform is given only the variables its project uses.

| File | Committed | Holds |
|---|---|---|
| `services/backend/src/pharma_agent/settings.yaml` | yes | backend values that are the same in every deployment: retrieval and rerank parameters, memory, jobs, quotas, budget limits, guardrail and corpus defaults, LLM options that do not depend on the provider |
| `.env` (root) | no | every secret and per-deployment value of every project, local values |
| `.env.example` (root) | yes | every variable, one section per consumer: backend (`PHARMA_*`), frontend (`API_INTERNAL_URL`, `PUBLIC_SITE_URL`, `API_PROXY_SECRET`, `THEME_COOKIE_SECRET`), lab (`KAGGLE_*`, `OPENROUTER_API_KEY`, `PHARMA_DATA_DIR`), local stack (compose ports, `LLAMA_*`, `GGUF_DIR`, `DEMO_RERANKER`, …) |
| `.env.production` (root) | no | production values of the backend and frontend sections; used to run backend scripts against production and as the source `devops/vercel/sync_env.py` pushes from |

- Removed: `backend/.env*`, `frontend/.env*`, `pharma-lab/.env*`, `backend/.env.production*`
  (their variables merge into the root files; local values are merged by the owner from the
  old files, which are gitignored — the PR gives the merge command, it does not touch them).
- Variable names are not renamed (no Vercel or compose changes beyond paths).
- Production filtering: `sync_env.py` pushes `PHARMA_*` to the backend Vercel project and the
  frontend section's four names to the frontend project; lab and local-stack variables are
  never pushed.
- Loading:
  - backend: pydantic-settings reads the root `.env` when present (found from the repository
    root, not the working directory) and ignores variables without the `PHARMA_` prefix;
    scripts accept `--env-file` (e.g. `.env.production`); Docker/Vercel get variables from
    their environment, no file;
  - frontend: Vite `envDir` points at the repository root for `npm run dev`; the server
    reads `process.env` as today; compose passes the root `.env` to the container;
  - lab: `config/environment.py` loads the root `.env` (`PROJECT_ENV_FILE`); the lab's
    generated per-run backend env files (e.g. `no-backend.env`) are unchanged;
  - compose: interpolation and `env_file` both use the root `.env`.
  *(builder's call on the exact mechanism for each; behaviour must match the bullets above.)*

- Rule *(my call, corrects the conversation where model ids were listed under YAML)*: a value
  that differs between deployments goes in `.env`; a value that is the same everywhere goes in
  YAML.
- The YAML's values are today's effective values for those fields (code defaults unless every
  deployment overrides them identically), so no behaviour changes. The PR lists the Vercel
  environment variables the owner should delete because they moved to YAML, and
  `devops/vercel/sync_env.py` stops pushing them (and reports keys on Vercel it no longer
  manages rather than deleting them silently).
- Loading: pydantic-settings sources in priority init > environment > `.env` > `settings.yaml`
  > code defaults. The YAML ships inside the package (so the Vercel bundle and the Kaggle source zip
  carry it) and is found relative to the package, not the working directory; an env var may point to a
  different YAML *(builder's call: e.g. `PHARMA_SETTINGS_FILE`)*. The YAML must be in the
  Vercel function bundle.
- Tests:
  - `settings.yaml` contains no secret field (every `SecretStr` field, plus a named list of
    secret-like keys, is absent from it);
  - every key in `settings.yaml` is a valid `Settings` field (load with `extra="forbid"`);
  - the backend section of the root `.env.example` lists exactly the secret and
    per-deployment `Settings` fields — an existing equivalent test is extended rather than
    duplicated;
  - `sync_env.py` selects exactly `PHARMA_*` for the backend and the four frontend names for
    the frontend (unit test on its selection function).
- Values per environment that differ only in tuning (e.g. the demo's higher code-send limit)
  stay env overrides in compose, as today.

## Frontend

- `app/components/ui/`: re-add every installed component with
  `npx shadcn@latest add <names> --overwrite`, then re-apply only:
  1. 44 px touch sizes (including inside input groups) — as a `size` variant or CSS where
     possible;
  2. brand theme and the AA-contrast fix on primary hover — CSS variables in `app/app.css`
     where possible;
  3. `sidebar` state via `js-cookie` (Cookie Store API missing in some browsers);
  4. translated labels through i18n (`dialog`, `sheet`, `sidebar`, …: "Close" and similar).
  *(My call: customizations users need stay; each in-file edit gets a one-line comment saying
  why. Files are therefore not byte-identical to upstream; the goal is "upstream plus the
  listed, commented edits", nothing changed only to satisfy lint.)* The builder diffs each
  current file against its fresh upstream copy first and lists in the PR any other difference
  found, keeping it only if users would notice its loss. `toast.tsx` is not a stock component
  of this style: leave it as is.
  Components from other registries (`bubble`, `message`, `message-scroller`, `marker`, …) are
  re-added from their registry the same way *(builder's call: identify each source; if one has
  no registry, leave it and list it in the PR)*. Existing `*.browser.test.tsx` beside them stay
  and must pass.
- Biome: `app/components/ui/**` excluded from both lint and format, so re-adding a component
  never produces lint or format work.
- Rules in `app/features/**`, `app/routes/**`, shared code:

| Rule | Was | Now |
|---|---|---|
| `noExcessiveLinesPerFunction` | 60 | off |
| `noExcessiveCognitiveComplexity` | 10 | 15 |
| `noMagicNumbers` | on | off |
| `useMaxParams` | 4 | 4 (components take one props object) |
| JSDoc on every export (`app/jsdoc.test.ts`) | all of `app/` except `api/gen`, `components/ui` | only `app/lib/**`, `app/hooks/**` |
| feature → feature allow-list (biome overrides + `architecture.test.ts`) | per pair | removed; keep features ↛ routes, shared ↛ features/routes, `noImportCycles` |
| raw `button/input/select/textarea/dialog/table/label` in features/routes | banned | banned |
| type-aware promise rules, `noExplicitAny`, `noNonNullAssertion`, Tailwind order | on | on |
| coverage | 90% lines | 80% lines |

## Docs

- Delete: `docs/features.md`, `docs/launch-checklist.md`, `docs/performance-local.md`,
  `docs/cleanup/` (baseline, demo, log).
- Before deleting `launch-checklist.md`, move its still-valid operations (migrate, import the
  corpus, grant superadmin on production, Vercel/Neon/Qdrant setup facts) as a short runbook
  into `devops/README.md`, rewritten for the new scripts.
- Retire the old name and `docs/research/` *(owner's decision)*:
  - delete `docs/research/` and `docs/paper-v*/` entirely (about 5,800 lines of notes; they
    stay in git history);
  - write **one** spec, `docs/superpowers/specs/2026-12-08-research-findings.md`, holding only
    what is still needed: what code, specs, plans or the paper cite, or what is needed to
    reproduce a reported result. From today's references that is at least:
    - the key conclusions of the notes' README (research gap, nearest work to compare against,
      decision model facts, fair ReAct baseline, the three advisor papers);
    - the TypeSafe Jev contract and limits cited by `domain/agent/decisions.py` (notes 03 §7);
    - the phase D results cited by `2026-11-15-evaluation-design.md` (notes 08);
    - the dataset review findings that shaped the current corpus and golden sets (notes 07).
    Source-by-source summaries (DeepSeek harness, Codex loop, the literature survey's per-paper
    entries) and the v1 repo map are dropped unless one of the above needs them. Every
    reference to the old files is pointed at a section of this spec *(my call)*;
  - `08-phase-d-tables.py` is a script, not a document → into the lab
    (`lab/pharma-lab/tools/phase_d_tables.py`, kept runnable), referenced from the findings
    spec;
  - `methods-draft.tex` is paper source → `docs/report/drafts/methods-draft.tex` *(my call)*;
  - every mention of the old name in specs, plans and code comments is reworded; a check that
    `git grep` for the old name (any spelling) returns nothing runs in the PR.
- Keep: `docs/report/`, `docs/poster/`, `docs/presentation/`, `docs/superpowers/`.

## Rules and their checks (`AGENTS.md`, `docs/engineering-guide.md`)

- `AGENTS.md`: project list, the check commands per project, the few workflow rules
  (fix, never suppress; run every changed project's checks before saying done). It
  includes the guide with `@docs/engineering-guide.md`.
- `docs/engineering-guide.md`: one short section per area (Reuse, Backend layers, Backend
  code, Settings, Frontend, Tests, API), modelled on the template's guide. Each rule is one
  line ending in its check in brackets, e.g. `[import-linter]`, `[ruff C901]`, `[pyrefly]`,
  `[biome]`, `[test_architecture]`, `[CI coverage]`, or `[review]`.
- Rules marked `[review]` are those no tool can check (naming intent, "say what the name
  doesn't" docstrings, reuse-before-writing judgement). Every other rule must have a working
  check before the guide claims it.
- CI (`.github/workflows/ci.yml`) and pre-commit run the same commands as `AGENTS.md`:
  - backend: ruff check + format, pyrefly, lint-imports, pytest with
    `--cov=src --cov-fail-under=85` (CI today runs pytest without coverage — add it);
  - lab: as today (ruff, pyrefly, lint-imports, pytest);
  - frontend: biome lint + format, typecheck, `api:check`, `test:coverage` with the 80% gate
    (CI today runs `test:unit` only — switch to the coverage run *(builder's call whether
    browser tests run in the same job)*);
  - hadolint on `devops/docker/*.Dockerfile` (pre-commit `files:` updated), gitleaks, uv-lock.
- Backend coverage gate lowered from 90% to 85%.

## Delivery: one PR, seven stages in order

Branch `chore/repo-standardization`, one PR. Each stage ends with every project's checks
green and its own commit(s):

1. **docs + devops**: delete leftovers (runbook moved first), retire the old name, compose,
   Docker and `fetch-models.sh` into `devops/`, demo tooling into the lab.
2. **layout**: `services/backend`, `services/frontend`, `lab/pharma-lab`; data and
   `.gitignore` rules moved exactly.
3. **backend layers + scripts**: `shared`, `infra`, ports to `domain`, wiring to
   `api/composition`, contracts, CLI → scripts, lab wiring, its drift test, Kaggle kernel path.
4. **auth split**: `api/auth/` + `infra` adapters; then the "api reaches infra only through
   its composition" contract.
5. **settings**: `settings.yaml`, one root `.env`, loading order, tests, `sync_env.py`.
6. **frontend**: shadcn re-added, Biome and test rule changes, CI coverage run.
7. **guide**: `AGENTS.md` and `docs/engineering-guide.md` rewritten, every rule with its check.

The template changes (section "Template repository and two-way sync") are made in that
repository alongside; the ViPharmind side of the sync lands in stages 6–7.

The PR body starts with the owner's steps at merge: set Vercel Root Directory to
`services/backend` and `services/frontend`, delete the Vercel variables that moved to
`settings.yaml` (listed), and merge the local `.env` files with the given command.
Behaviour is unchanged (backend API tests, frontend tests and the e2e Playwright suite where
the stack is available).

## Template repository (`~/personal/resource/uv-monorepo-template`) and two-way sync

The owner asked that what is good in either repository be synced to the other *(owner's
decision; the item list is my call)*. "Reuse before writing" with the popularity bar is already
in the template's guide, word for word in substance; nothing to add there.

**Template ← ViPharmind**

1. **`ignore_imports` rule made consistent.** `AGENTS.md` forbids `ignore_imports`, while each
   service's contract "Only api/dependencies.py builds infra adapters" (worker: `runner`) uses
   one for the composition root. Reword: that single entry is the only allowed
   `ignore_imports`. A test in each service asserts it is the only one.
2. **Operations scripts.** `scripts/` (outside the package, one file per task, wires what it
   uses, may import any layer, nothing imports it) as an entry point next to `api` and
   `worker`; "no CLI inside the package".
3. **Settings split.** Root `.env` for secrets and per-deployment values; a committed
   `settings.yaml` in the package for values the same everywhere (stated, not demonstrated).
4. **Errors as problem+json (RFC 9457)** with a stable `code`, instead of
   `{"detail": "<message>"}`: the sample services' `api/app.py` handlers return
   `application/problem+json` with `type`, `title`, `status`, `detail`, `code`; their API tests
   assert it. Status list extended to ViPharmind's (`201`, `204`, `401`, `403`, `404`, `409`,
   `413`, `422`, `429`, `503`), each used only when a service has the case.
5. **Rules the template lacks:** async end to end, no blocking I/O on an async path
   `[ruff ASYNC]`; permissions checked in `application`, not only at the edge `[review]`;
   untyped third-party libraries get stubs in `typings/`, never a suppression `[pyrefly]`;
   tests touching a real database or network are marked `integration` and excluded by default
   (`addopts = ["-m", "not integration"]`, marker declared) `[pytest]`.
6. **Guide format:** every rule ends with its check in brackets, as in ViPharmind, guarded by
   the same kind of test.

**ViPharmind ← template**

1. **CI lint = pre-commit:** CI's lint job runs `uv run pre-commit run --all-files
   --show-diff-on-failure`, so CI and pre-commit cannot drift; per-tool lint steps in CI are
   removed (tests and coverage stay per project).
2. **CI builds every Docker image** (no push) — `devops/docker/*.Dockerfile`.
3. **`detect-private-key`** pre-commit hook.
4. **`docs/prompting-instruction.md`** copied from the template (ViPharmind writes LLM
   prompts); `AGENTS.md` points to it for any prompt change. It is a guide like
   `engineering-guide.md`, so it may live in `docs/`.
   Not synced: the template's GitHub community files (CONTRIBUTING, issue and PR templates;
   ViPharmind has one author) and "never run git commit" (a template-only working rule).

The template's own checks (its `AGENTS.md` commands for every service) pass after the change.
The template's `AGENTS.md` says humans commit: the changes are left uncommitted there for
the owner.

## Left to the builder

Exact import-linter encoding, script argument parsing, YAML file name/override variable,
`main.py` invocation, the lab drift comparison, which non-shadcn registries the chat
components come from, and splitting any PR further if it gets too large to review.
