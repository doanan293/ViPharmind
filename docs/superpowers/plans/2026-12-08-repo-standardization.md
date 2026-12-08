# Repository Standardization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring ViPharmind to the layout and rules of `~/personal/resource/uv-monorepo-template`:
services under `services/`, lab under `lab/`, ops files under `devops/`, a real Clean Architecture
backend without a CLI, one root `.env` plus a committed `settings.yaml`, upstream shadcn with
normal frontend rules, and a short guide whose every rule names its check.

**Architecture:** One branch (`chore/repo-standardization`), one PR, six stages (Parts 1–6) plus
the template changes (Part 7); every stage ends green on every project's checks with its own
commits. Moves use `git mv`
so history follows. Behaviour visible to users and the API contract do not change.

**Tech Stack:** uv workspace (Python 3.12, FastAPI, pydantic-settings, SQLAlchemy, alembic,
fastapi-users, import-linter, ruff, pyrefly, pytest), React Router 8 + Biome + Vitest + orval +
shadcn, Docker Compose, GitHub Actions, pre-commit, Vercel.

**Spec:** `docs/superpowers/specs/2026-12-08-repo-standardization-design.md` (read it first; this
plan only adds the decisions the spec leaves open).

## Global Constraints

- No `ignore_imports`, `# noqa`, `# type: ignore`, `# pyrefly: ignore`, `biome-ignore`,
  `@ts-ignore`, disabled rules or loosened backend contracts to get green.
- No `Co-Authored-By` or other Claude attribution lines in commits or PR bodies (owner rule).
- The old second-paper name (`paper-v*`, "paper v*" in prose, any case) must not appear in the
  repository after Part 1; check: `git grep -n -i -E "paper[-_ ]?v2"` prints nothing.
- Paper sources stay where they are: `docs/report/`, `docs/poster/`, `docs/presentation/`.
- `pharma-lab/data` (579 MB, gitignored) is moved, never regenerated; the root `.gitignore`
  data rules are rewritten for the new path with identical meaning.
- Backend coverage gate 85% (`--cov=src --cov-fail-under=85`); frontend 80% lines/statements.
- Each part ends with every changed project's checks passing (commands in "Checks" below).
- Vercel and local env: the PR body starts with the owner's steps at merge — set Vercel Root
  Directory to `services/backend` and `services/frontend`, delete the Vercel variables Part 5
  lists, merge the local `.env` files with the command from Task 5.2.

### Checks (run from the project directory; paths after Part 2)

```bash
# services/backend
uv run ruff check . && uv run ruff format --check .
uv run pyrefly check --min-severity warn
uv run lint-imports
uv run pytest -m "" --cov=src --cov-fail-under=85 -q      # needs Docker for integration
# lab/pharma-lab
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyrefly check --min-severity warn && uv run lint-imports && uv run pytest -q
# services/frontend
npm run check && npm run typecheck && npm run test:coverage && npm run api:check
# repo root
pre-commit run --all-files
```

## Review Focus

1. **A path missed by the moves** (CI `paths-filter`, pre-commit `files:` regexes, Dockerfile
   `COPY`, compose `context`/`env_file`, Vercel `excludeFiles`, lab `paths.py`, `.gitignore`
   data rules): the job silently stops running or the image builds without a file. Pinned by
   Task 2.3's path test and a CI dry run of every job.
2. **`pharma-lab data push` archiving a different file set after the move**: pinned by Task 2.2
   comparing `git status --ignored` listings under the data dir before and after.
3. **Effective backend settings drifting when values move to `settings.yaml`/root `.env`**
   (lab run identity depends on them): pinned by Task 5.2's before/after dump comparison.
4. **Login, OAuth, OTP, CSRF and session cookie behaviour changing in the auth split**: pinned
   by running the unchanged auth and account test modules in Task 4.2 (imports-only edits).
5. **A re-added shadcn component losing Vietnamese labels, touch size or contrast**: pinned by
   the existing `*.browser.test.tsx` plus Task 6.1's i18n/touch-size assertions.

---

## Part 1 — docs and devops

### Task 1.1: Delete leftovers, keep the runbook

**Files:**
- Delete: `docs/features.md`, `docs/launch-checklist.md`, `docs/performance-local.md`, `docs/cleanup/`
- Create: `devops/README.md`

- [ ] **Step 1:** Write `devops/README.md` with two sections: "Local stack" (the compose commands
  now in root `README.md`, unchanged for now) and "Production runbook": migrate, import the
  `formulary` corpus with `--publish`, grant superadmin, health check, and the infrastructure
  facts from `launch-checklist.md` (Neon Singapore `neondb` with pooler DSN; Qdrant Cloud free
  cluster in US Oregon auto-pausing after a week, kept alive by the daily Vercel cron; Vercel
  projects `vipharmind-api` region `sin1` and `vipharmind`; Resend for mail; OpenRouter is the
  only paid service). Commands keep today's `pharma-agent …` form; Part 3 rewrites them.
- [ ] **Step 2:** `git rm -r docs/features.md docs/launch-checklist.md docs/performance-local.md docs/cleanup`
- [ ] **Step 3:** `git grep -n -E "features\.md|launch-checklist|performance-local|docs/cleanup"` prints nothing outside `docs/superpowers/` (old specs/plans may keep history mentions only if they are not the retired paper name).
- [ ] **Step 4:** Commit `docs: remove leftovers of the other research topic; production runbook in devops/README.md`.

### Task 1.2: One research-findings spec; retire the old name

**Files:**
- Create: `docs/superpowers/specs/2026-12-08-research-findings.md`
- Create: `docs/report/drafts/methods-draft.tex` (moved), `pharma-lab/tools/phase_d_tables.py` (moved)
- Delete: `docs/research/`, `docs/paper-v*/`
- Modify: `backend/src/pharma_agent/domain/agent/decisions.py:1-6`, `docs/superpowers/specs/2026-11-15-*.md`, `docs/superpowers/plans/2026-11-15-evaluation-remaining.md`, `docs/superpowers/plans/2026-11-26-clean-and-optimize.md`, `docs/superpowers/specs/2026-11-26-clean-and-optimize-design.md`

- [ ] **Step 1:** Write the findings spec with these sections, content condensed from the notes
  (keep numbers, sources and verification marks; drop per-source walkthroughs):
  `## 1. Conclusions` (from the notes' README "Kết luận chính"), `## 2. Decision model (TypeSafe Jev)` (notes 03, at least §7 which `decisions.py` cites: API, limits, price, latency, calibration, risks), `## 3. Fair ReAct baseline` (from notes 01/02 conclusions only), `## 4. Dataset review` (notes 07 findings and decisions), `## 5. Phase D results` (notes 08, tables regenerated by `pharma-lab/tools/phase_d_tables.py`), `## 6. Sources` (the citation list the paper uses from notes 04/05).
- [ ] **Step 2:** `git mv docs/paper-v*/methods-draft.tex docs/report/drafts/methods-draft.tex`; `git mv docs/research/paper-v*/08-phase-d-tables.py pharma-lab/tools/phase_d_tables.py`; fix its docstring path; run it once with `--help` (or its usage line) to prove it still imports.
- [ ] **Step 3:** `git rm -r docs/research docs/paper-v*`.
- [ ] **Step 4:** Reword every remaining match of `git grep -n -i -E "paper[-_ ]?v2"`: paths → the findings spec section (`decisions.py` → `docs/superpowers/specs/2026-12-08-research-findings.md §2`; evaluation spec lines 119/140 → `§5` and the new tool path); prose mentions → "the extended paper". The two repo-standardization docs must also pass (they use the `paper-v*` wildcard form only).
- [ ] **Step 5:** Verify: the grep prints nothing; `cd backend && uv run ruff check src/pharma_agent/domain/agent/decisions.py`.
- [ ] **Step 6:** Commit `docs: one research-findings spec; retire the old paper name`.

### Task 1.3: Compose, Dockerfiles, demo tooling and model fetch out of the root

**Files:**
- Move: `compose*.yaml` → `devops/compose/`; `backend/Dockerfile` + `.dockerignore` → `devops/docker/backend.Dockerfile` (+ `backend.Dockerfile.dockerignore`); `frontend/Dockerfile` + `.dockerignore` → `devops/docker/frontend.Dockerfile` (+ `.dockerignore`); `scripts/fetch-models.sh` → `devops/fetch-models.sh`; `scripts/demo-stack.sh` → `pharma-lab/demo/demo_stack.sh`; `scripts/demo-video.py` → `pharma-lab/demo/demo_video.py`; `scripts/test_demo_video.py` → `pharma-lab/tests/demo/test_demo_video.py`
- Modify: every file from `git grep -l -E "compose(\.[a-z-]+)?\.yaml|scripts/(demo|fetch)|backend/Dockerfile|frontend/Dockerfile"`, `.github/workflows/ci.yml`, `.pre-commit-config.yaml` (hadolint `files: (^|/)[^/]*Dockerfile$`), `README.md`, `devops/README.md`, `frontend/playwright.demo.config.ts`, `frontend/tests/demo/support/demo.ts`, `pharma-lab/src/pharma_lab/runtime/compose.py`, `pharma-lab/tests/runtime/test_compose*.py`

- [ ] **Step 1:** `git mv` everything listed; `rmdir scripts`.
- [ ] **Step 2:** Compose files: every relative path is relative to the compose file's directory, so set build `context: ../..` with `dockerfile: devops/docker/<x>.Dockerfile`, `env_file: ../../backend/.env` (Part 5 changes it to the root file), `./devops/cli-proxy-api/...` → `../cli-proxy-api/...`, nginx mounts → `../nginx/...`. Run everything from the repo root as `docker compose -f devops/compose/compose.yaml [-f devops/compose/<override>.yaml] --env-file .env …` and use that one form in every doc and script.
- [ ] **Step 3:** Frontend Dockerfile now builds with context = repo root: prefix its `COPY` sources with `frontend/`.
- [ ] **Step 4:** Update `demo_stack.sh` (paths to compose files, `GGUF_DIR` default `./ai-models/gguf` relative to the repo root found via `git rev-parse --show-toplevel`), `demo_video.py` usage line, and the lab's `runtime/compose.py` compose paths.
- [ ] **Step 5:** Verify: `docker compose -f devops/compose/compose.yaml config -q` and the same with each override; `docker build -f devops/docker/backend.Dockerfile .` and `-f devops/docker/frontend.Dockerfile .` succeed; `cd pharma-lab && uv run pytest tests/demo tests/runtime -q` passes; `pre-commit run hadolint --all-files` checks both Dockerfiles.
- [ ] **Step 6:** Commit `chore(devops): compose, Dockerfiles and model fetch under devops/; demo tooling in the lab`.

---

## Part 2 — layout

### Task 2.1: Move the projects

**Files:**
- Move: `backend/` → `services/backend/`, `frontend/` → `services/frontend/`, `pharma-lab/` → `lab/pharma-lab/` (tracked files via `git mv`; then `mv` the ignored `pharma-lab/data`, `.env*`, `node_modules`, caches)
- Modify: root `pyproject.toml` (`members = ["services/backend", "lab/pharma-lab"]`), `uv.lock` (regenerate with `uv lock`), both projects' `[tool.ruff] extend = "../../ruff.toml"`, `services/frontend/biome.json` `vcs.root: "../.."`

- [ ] **Step 0:** Do Task 2.2 Step 1 (record the data listings) before anything moves.
- [ ] **Step 1:** Moves above; `uv lock && uv sync`; `cd services/frontend && npm ci`.
- [ ] **Step 2:** Verify: `uv run --directory services/backend pytest -q`, `uv run --directory lab/pharma-lab pytest -q`, `npm --prefix services/frontend run check` all pass (path-sensitive failures are fixed in 2.2–2.3).

### Task 2.2: Data and ignore rules

**Files:** Modify: `.gitignore`, `lab/pharma-lab/src/pharma_lab/config/paths.py`, `lab/pharma-lab/tests/test_repository_data_policy.py`, every lab file from `git grep -l "pharma-lab/"` under `lab/`

- [ ] **Step 1:** Before the move (on `main`), record `git status --ignored --porcelain pharma-lab/data | sort > /tmp/…/ignored-before.txt` and `git ls-files pharma-lab/data | sort > …/tracked-before.txt` (scratchpad).
- [ ] **Step 2:** Rewrite every `pharma-lab/` rule in `.gitignore` to `lab/pharma-lab/` with the same patterns and order.
- [ ] **Step 3:** After the move: the same two listings for `lab/pharma-lab/data`, with the `lab/` prefix stripped, are identical to the before files (`diff` prints nothing).
- [ ] **Step 4:** Fix `paths.py` roots (`REPO_ROOT` = `parents[...]` adjusted for the extra level; `BACKEND_SOURCE_ROOT` → `services/backend/src`) and data-policy test paths; `uv run --directory lab/pharma-lab pytest -q` passes.

### Task 2.3: Every other path, and a test that guards them

**Files:**
- Modify: `.github/workflows/ci.yml` (paths-filter globs, `matrix.project` values `services/backend`, `lab/pharma-lab`, frontend `working-directory`), `.pre-commit-config.yaml` (`files:` and `--directory` for pyrefly/lint-imports/biome/typecheck/api-drift/uv-lock), `devops/compose/*.yaml`, `devops/docker/*.Dockerfile` (`COPY` sources, `--package` unchanged), `services/backend/vercel.json`, `services/frontend/package.json` (`api:openapi` → `../backend`), `devops/vercel/sync_env.py`, `devops/history/*`, `README.md`, `AGENTS.md`, `CLAUDE.md`, `devops/README.md`, project READMEs, lab guides
- Create: `devops/test_repo_paths.py`

- [ ] **Step 1: Write the failing test** `devops/test_repo_paths.py`:

```python
OLD = re.compile(r"(?<![\w/.-])(backend|frontend|pharma-lab)/")
CHECKED = [
    ".github/workflows/ci.yml",
    ".pre-commit-config.yaml",
    "devops/compose/*.yaml",
    "devops/docker/*",
    "services/*/package.json",
    "services/backend/vercel.json",
    "AGENTS.md",
    "README.md",
    "devops/README.md",
]


def test_config_files_use_the_new_project_paths() -> None:
    offenders = [
        f"{p}:{n}" for p in _files(CHECKED) for n, line in _lines(p) if OLD.search(line)
    ]
    assert offenders == []
```

  Run with `uv run pytest devops -q` (root dev group has pytest); add it to CI's lab job or a new `repo` job and to pre-commit.
- [ ] **Step 2:** Run it: FAIL listing the stale paths. Fix them all. Run: PASS.
- [ ] **Step 3:** Verify every Checks block passes; `act`-free CI check: push the branch and confirm every CI job ran (none skipped by a stale filter).
- [ ] **Step 4:** Commit `chore: services/ and lab/ layout`.

---

## Part 3 — backend layers and scripts

All paths below are under `services/backend/`; package root `src/pharma_agent/`.

### Task 3.1: `shared/` and `infra/`

**Files:**
- Move: `infrastructure/` → `infra/` (`git mv`), `infra/settings.py` → `shared/settings.py`, base errors of `application/errors.py` (`ApplicationError` and the cross-feature `AgentUnavailable`, `ServiceNotConfigured`, `ServiceStarting`) → `shared/errors.py`
- Modify: every import (`git grep -l "pharma_agent.infrastructure"` across services/backend, lab, tests); `alembic.ini`/`alembic_config.py` script location; `tests/infrastructure/` → `tests/infra/`; `tests/test_architecture.py` `STATE_FREE_LAYERS = ("domain", "application", "infra")`

**Interfaces:** Produces `pharma_agent.shared.settings.Settings` (same class), `pharma_agent.shared.errors.ApplicationError` (same class); `application/errors.py` keeps only feature-agnostic re-raise helpers if any, otherwise is deleted.

- [ ] **Step 1:** Moves and import rewrites (a `sed` over `pharma_agent.infrastructure` → `pharma_agent.infra`, then the two module moves).
- [ ] **Step 2:** `uv run pytest -q && uv run pyrefly check --min-severity warn` pass (contracts still old; fixed in 3.4).
- [ ] **Step 3:** Commit `refactor(backend): infra and shared packages`.

### Task 3.2: Ports to `domain`; adapters stop importing `application`

**Files:**
- Move: `application/tracing.py` → `domain/observability/tracing.py` (`TraceHandle`, `TurnTracer`, `ScoreSink`, `Tracing` and its null implementation)
- Move: `infra/retrieval/scope_resolver.py` → `application/access/scope_resolver.py`, class renamed `CollectionScopeResolver` (it only combines `ActorResolver` and the `CollectionRepository` port; it implements `domain.retrieval.ports.ScopeResolver`)
- Test: `tests/application/access/test_scope_resolver.py` (moved from the infra test if one exists)

- [ ] **Step 1:** Moves, renames, import rewrites.
- [ ] **Step 2:** Verify `git grep -n "from pharma_agent.application" src/pharma_agent/infra` prints only `infra/auth/users.py` (handled in Part 4) and the wiring files moved in 3.3.
- [ ] **Step 3:** `uv run pytest -q` passes. Commit `refactor(backend): tracing ports in domain; scope resolver is application logic`.

### Task 3.3: Wiring in `api/composition/`; `api/dependencies.py`; `main.py`

**Files:**
- Move: `infra/container.py`, `infra/composition.py`, `infra/maintenance.py`, `infra/account_factory.py`, `infra/collections_factory.py`, `infra/corpus_factory.py`, `infra/organizations_factory.py`, `infra/publishing_factory.py`, `infra/notifications/factory.py` → `api/composition/{container,agent,maintenance,accounts,collections,corpus,organizations,publishing,notifications}.py`; `infra/openai_client.py` stays in `infra/llm/openai_client.py` (adapter helper)
- Move: `api/deps.py` → `api/dependencies.py`
- Create: `src/pharma_agent/main.py`
- Modify: `api/app.py`, `api/asgi.py`, routers' imports, `vercel.json`/`[tool.vercel]` unchanged entry `src/pharma_agent/api/asgi.py`

**Interfaces:**
- Produces: `pharma_agent.api.composition.agent.build_application(settings, *, tracer=None, database=None, llm=None, embedder=None, decision=None, agent_model=None) -> Application` and `build_retrieval_service(...)` (signatures unchanged from `infrastructure/composition.py`); `pharma_agent.api.composition.container.open_container(...)`, `Container` (unchanged); `pharma_agent.main.main(argv: list[str] | None = None) -> None` (runs uvicorn on the API app; `--host`, `--port` default to `Settings().api`, `--reload` flag).

- [ ] **Step 1:** Moves and import rewrites; any class in a moved file that is an adapter (not wiring) goes back under `infra/`.
- [ ] **Step 2:** `main.py`: `main(argv)` with `argparse` (`--host`, `--port`, `--reload`), defaults from `Settings().api`; `if __name__ == "__main__": main()`. Dockerfile `CMD ["python", "-m", "pharma_agent.main"]`.
- [ ] **Step 3:** Test `tests/test_main.py::test_main_starts_uvicorn_with_settings` (monkeypatch `uvicorn.run`, assert host/port/factory target).
- [ ] **Step 4:** `uv run pytest -q` passes. Commit `refactor(backend): wiring at the API entry point`.

### Task 3.4: Contracts that encode the layers

**Files:** Modify: `pyproject.toml` `[tool.importlinter]`, `tests/test_import_contracts.py`

Contracts: replace the first and the last two existing ones; keep "domain is framework-free",
"application reaches … through domain ports", "application features are independent". The
layers contract is encoded exactly like the template (`services/order-service/pyproject.toml`):

```toml
[[tool.importlinter.contracts]]
name = "Dependencies point inward: api -> application | infra -> domain -> shared"
type = "layers"
containers = ["pharma_agent"]
layers = ["api", "application | infra", "domain", "shared"]
```

`application | infra` are independent siblings, so neither may import the other; `main` sits
outside the layers (entry point).

The contract "api outside api.composition imports neither infra nor domain" is added in Part 4
(needs the auth split).

- [ ] **Step 1: Failing tests** in `tests/test_import_contracts.py`: `test_layers_contract_matches_the_template` (the contract above, exact layers list). Run: FAIL.
- [ ] **Step 2:** Write the contracts; run `uv run lint-imports`. Any break is fixed by moving code (never by an ignore): expected only `infra/auth/users.py → application` — move `users.py` temporarily to `api/composition/auth.py` (Part 4 splits it).
- [ ] **Step 3:** `uv run lint-imports && uv run pytest -q` pass. Commit `refactor(backend): import contracts for inward dependencies`.

### Task 3.5: Scripts replace the CLI

**Files:**
- Create: `services/backend/scripts/{check,ask,export_openapi,grant_superadmin,revoke_superadmin,import_corpus,corpus}.py` (one task each; `corpus.py` only if `cli.py` has corpus subcommands beyond import — list them from `cli.py` and give each its own file), `scripts/_env.py` (shared `--env-file` parsing and `Settings` loading only)
- Delete: `src/pharma_agent/cli.py`, `[project.scripts]`, `typer` from dependencies if unused, `tests/test_cli.py`, `tests/test_cli_corpus.py`, `tests/infra/test_superadmin_cli.py` (replaced)
- Test: `tests/scripts/test_<script>.py` (import the script by path with `runpy`/`importlib.util.spec_from_file_location`), `tests/test_layout.py::test_backend_has_no_console_scripts`
- Modify: `pyproject.toml` (ruff/pyrefly include `scripts`), `services/frontend/package.json` `api:openapi` → `uv run --directory ../backend python scripts/export_openapi.py --output ../frontend/openapi.json`, `devops/README.md` runbook, `README.md`, `lab/pharma-lab/demo/demo_stack.sh`, compose `backend-migrate` command → `alembic upgrade head`

**Interfaces:** each script: `def main(argv: list[str] | None = None) -> int`; `if __name__ == "__main__": raise SystemExit(main())`. Each wires only what it uses, importing `pharma_agent.api.composition` builders (scripts are an entry point, like the API).

- [ ] **Step 1: Failing tests** — port each old CLI test to its script (same assertions on output and exit code), plus:

```python
def test_backend_has_no_console_scripts() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert "scripts" not in project
```

- [ ] **Step 2:** Write the scripts; delete `cli.py` and the entry point.
- [ ] **Step 3:** `migrate` → `uv run alembic upgrade head` from `services/backend` (alembic env already reads `Settings`); test `tests/infra/persistence/test_alembic_config.py` still passes.
- [ ] **Step 4:** Coverage: scripts are outside `src`, so the 85% gate covers the package only; `uv run pytest -m "" --cov=src --cov-fail-under=85 -q` passes. CI's backend job gets the gate: measure `uv run pytest -q --cov=src` (no integration); if it is ≥ 85% add `--cov=src --cov-fail-under=85` to the CI step, otherwise run the backend job with Postgres and Qdrant service containers and `-m ""` so the gate applies to the whole suite.
- [ ] **Step 5:** Commit `refactor(backend): operations scripts replace the CLI`.

### Task 3.6: The lab wires the agent itself

**Files:**
- Create: `lab/pharma-lab/src/pharma_lab/runtime/agent_wiring.py` (copies `build_application` and `build_retrieval_service` from `api/composition/agent.py`, importing only `pharma_agent.{shared,domain,application,infra}`)
- Modify: `lab/.../e2e/harness.py`, `lab/.../evaluation/backend_retrieval.py`, `lab/.../e2e/kernel_worker.py` (replace the `pharma_agent.cli` call at line ~345 with alembic `command.upgrade(Config(...), "head")` built in code from the package's migrations dir, and the corpus import with the application service wired by `agent_wiring`), lab `pyproject.toml` (new contract below)
- Test: `lab/pharma-lab/tests/runtime/test_agent_wiring_matches_backend.py`

```toml
[[tool.importlinter.contracts]]
name = "the lab never imports the backend's HTTP layer"
type = "forbidden"
source_modules = ["pharma_lab"]
forbidden_modules = ["pharma_agent.api", "pharma_agent.main"]
```

- [ ] **Step 1: Failing test** `test_lab_and_backend_build_the_same_agent`: build both from the same `Settings` with fake `llm`, `embedder`, `decision`, `agent_model`; assert equal: per-role `ResolvedEndpoint` (`settings.llm` resolution), retrieval stack parameters (`mode`, `prefetch_k`, `rrf_k`, `candidate_k`, rerank `top_n`/`max_candidates`), `deps.budget`, guard thresholds, and the set of graph node names. Run: FAIL (module missing).
- [ ] **Step 2:** Write `agent_wiring.py`; switch the lab imports; add the contract. Run the test: PASS; `uv run lint-imports` passes.
- [ ] **Step 3:** Kaggle kernel: `test_kernel_worker*` tests updated to the new calls pass; build the kernel source zip once (`pharma-lab` kaggle packaging command) and assert it contains `pharma_agent/settings.yaml`-ready package dir and the migrations.
- [ ] **Step 4:** Commit `refactor(lab): wire the production agent without the backend's HTTP layer`.

---

## Part 4 — auth split

### Task 4.1: fastapi-users glue in `api/auth/`, database side in `infra/`

**Files:**
- Split `api/composition/auth.py` (was `infrastructure/auth/users.py`, 467 lines):
  - `api/auth/users.py`: `UserRead`, `UserCreate`, `UserManager`, `TrackedDatabaseStrategy`, `Auth`, `build_auth`, `include_auth_routes`, `SESSION_COOKIE_NAME`, `SESSION_TOUCH_INTERVAL` — typed against `fastapi_users.models.UserProtocol[uuid.UUID]` and `fastapi_users.authentication.strategy.db.AccessTokenProtocol[uuid.UUID]`, never `UserTable`/`AccessTokenTable`
  - `infra/auth/{client_ip,passwords,session_cleanup,superadmin}.py` stay; `client_ip.py` moves to `api/auth/client_ip.py` if it only reads `Request`
  - `api/composition/auth.py`: builds `SQLAlchemyUserDatabase(session, UserTable)` and `SQLAlchemyAccessTokenDatabase(session, AccessTokenTable)` and passes them into `build_auth`
- Modify: `api/dependencies.py` (current-user dependency returns `str` user id as routers already expect; nothing outside `api/composition` names `UserTable`), `api/csrf.py`, `api/app.py`

**Interfaces:** `build_auth(settings: AuthSettings, *, user_db_factory: Callable[[AsyncSession], BaseUserDatabase[UserProtocol[uuid.UUID], uuid.UUID]], token_db_factory: Callable[[AsyncSession], AccessTokenDatabase[AccessTokenProtocol[uuid.UUID]]], accounts: AccountService, sessions: async_sessionmaker[AsyncSession]) -> Auth` (other parameters as today).

- [ ] **Step 1:** Split as above; the auth and account test modules (`tests/api/**/test_auth*.py`, `test_account*.py`, CSRF, OAuth, OTP, session tests) change imports only. Run them: PASS with no assertion edits.
- [ ] **Step 2:** Commit `refactor(backend): fastapi-users glue in api/auth, user database in the wiring`.

### Task 4.2: The last contract

**Files:** Modify: `pyproject.toml`, `tests/test_import_contracts.py`

```toml
[[tool.importlinter.contracts]]
name = "api reaches infra and domain only through api.composition"
type = "forbidden"
source_modules = ["pharma_agent.api.app", "pharma_agent.api.asgi", "pharma_agent.api.auth", "pharma_agent.api.csrf", "pharma_agent.api.dependencies", "pharma_agent.api.errors", "pharma_agent.api.openapi", "pharma_agent.api.problems", "pharma_agent.api.routers", "pharma_agent.api.schemas", "pharma_agent.api.ui_stream"]
forbidden_modules = ["pharma_agent.infra", "pharma_agent.domain"]
allow_indirect_imports = true
```

- [ ] **Step 1: Failing test** `test_every_api_module_outside_composition_is_in_the_contract` (lists `api/*` modules and packages except `composition`, compares with `source_modules`). Run: FAIL.
- [ ] **Step 2:** Add the contract; fix breaks by moving code (an `api` module needing a domain type gets it re-exported from the application feature that owns it). `uv run lint-imports && uv run pytest -m "" --cov=src --cov-fail-under=85 -q` pass.
- [ ] **Step 3:** Commit `refactor(backend): api reaches infra only through its composition`.

---

## Part 5 — settings

### Task 5.1: `settings.yaml` for values that are the same everywhere

**Files:**
- Create: `services/backend/src/pharma_agent/settings.yaml`
- Modify: `shared/settings.py` (`settings_customise_sources`: init > env > dotenv > `YamlConfigSettingsSource(yaml_file=<package dir>/settings.yaml)` > defaults; YAML path overridable by `PHARMA_SETTINGS_FILE`), `services/backend/pyproject.toml` (`pydantic-settings[yaml]`)
- Test: `tests/shared/test_settings_sources.py`

YAML-owned fields (exact list; everything else stays env):
`llm.{timeout_seconds,max_retries,decision_timeout_seconds,decision_total_seconds}`,
`retrieval.{mode,prefetch_k,rrf_k,candidate_k,max_concurrent_searches}`,
`retrieval.embedding.{timeout_seconds,max_retries}`,
`retrieval.rerank.{top_n,max_candidates,timeout_seconds,max_concurrent}`, `budget.*`,
`auth.{session_lifetime_seconds,code_sends_per_ip_per_hour,login_failures_per_window}`,
`memory.*`, `corpus.*`, `jobs.{max_attempts,stale_after_seconds}`, `quotas.*`,
`email.timeout_seconds`, `sms.allowed_country_codes`, `qdrant.timeout_seconds`.
Their values are today's code defaults; the code defaults for these fields are removed so the
YAML is the single source.

- [ ] **Step 1: Failing tests:** `test_yaml_holds_no_secret_field` (walk `Settings` for `SecretStr` and names matching `secret|api_key|password|dsn|token`; none in the YAML), `test_yaml_keys_are_settings_fields` (`extra="forbid"` load of the YAML alone), `test_yaml_holds_exactly_the_yaml_owned_fields` (constant `YAML_OWNED` above), `test_env_overrides_yaml` (`monkeypatch.setenv("PHARMA_RETRIEVAL__PREFETCH_K", "7")` wins), `test_yaml_found_outside_the_working_directory` (`monkeypatch.chdir(tmp_path)`). Run: FAIL.
- [ ] **Step 2:** Before editing, dump `Settings().model_dump(mode="json")` with an empty environment to the scratchpad (`before.json`).
- [ ] **Step 3:** Implement; tests PASS; dump again (`after.json`); `diff` shows no change. Same dump comparison with the lab's Kaggle backend env file and with `compose.demo.yaml`'s environment (Review Focus 3).
- [ ] **Step 4:** Commit `feat(backend): settings.yaml for values shared by every deployment`.

### Task 5.2: One root `.env`

**Files:**
- Create: root `.env.example` (sections: backend `PHARMA_*` — only non-YAML fields; frontend four names; lab `KAGGLE_*`, `OPENROUTER_API_KEY`, `PHARMA_DATA_DIR`; local stack — today's root `.env.example` content)
- Delete: `services/backend/.env.example`, `services/backend/.env.production.example`, `services/frontend/.env.example`, `lab/pharma-lab/.env.example`
- Modify: `shared/settings.py` (`env_file=<repo root>/.env` when it exists, found by walking up from the package to the directory holding `uv.lock`; `extra="ignore"` for non-`PHARMA_` keys), `services/frontend/vite.config.ts` (`envDir: "../.."`), lab `config/environment.py` (`PROJECT_ENV_FILE` = repo root `.env`), compose `env_file: ../../.env`, `.gitignore` (root `.env`, `.env.production`; keep `!.env.example`), `devops/vercel/sync_env.py`, `.github/workflows/ci.yml` if it writes env files, docs
- Test: `tests/shared/test_settings_sources.py::test_root_env_is_read_from_any_directory`, existing `.env.example` test extended (`test_env_example_backend_section_lists_exactly_the_env_fields`), `devops/vercel/test_sync_env.py::test_selects_backend_and_frontend_variables`

**Interfaces:** `sync_env.select(env: dict[str, str], target: Literal["backend", "frontend"]) -> dict[str, str]` — backend: keys starting `PHARMA_` minus YAML-owned keys (prints those still set on Vercel as "delete on Vercel: …"); frontend: exactly `API_INTERNAL_URL`, `PUBLIC_SITE_URL`, `API_PROXY_SECRET`, `THEME_COOKIE_SECRET`.

- [ ] **Step 1: Failing tests** above. Run: FAIL.
- [ ] **Step 2:** Implement. Do not touch the owner's local `.env` files; the PR body will give the one-time merge command: `cat services/backend/.env services/frontend/.env lab/pharma-lab/.env .env 2>/dev/null > .env.merged` then review and rename, and the same for `.env.production`.
- [ ] **Step 3:** Run every Checks block and `docker compose -f devops/compose/compose.yaml --env-file .env config -q`.
- [ ] **Step 4:** Commit `feat: one root .env; settings.yaml for shared values`; keep the list of Vercel variables to delete (the YAML-owned `PHARMA_*` names `sync_env.py` reports) for the PR body.

---

## Part 6 — frontend and guide

All paths under `services/frontend/`.

### Task 6.1: shadcn back to upstream plus listed edits

**Files:** Modify: `app/components/ui/*.tsx`, `app/app.css`, `biome.json` (`files.includes` add `"!app/components/ui"`)

- [ ] **Step 1:** For each file in `app/components/ui/` (not tests), fetch upstream with `npx shadcn@latest add <name> --overwrite --yes` in a scratch copy of the project and `diff` against the current file; write the differences into the PR description, classified as: touch size, theme/contrast, sidebar cookie, i18n label, lint-only, other. Non-registry files (`toast.tsx`, and any of `bubble`, `message`, `message-scroller`, `marker` without a registry source) are left as they are and listed.
- [ ] **Step 2:** Add tests (if not already present) in `app/components/ui/*.browser.test.tsx`: `dialog` close button label comes from i18n in `vi` and `en`; `button` default and `input` heights are ≥ 44 px at a 390 px viewport; `sidebar` state persists through `js-cookie`. Run: PASS on the current code.
- [ ] **Step 3:** Overwrite in the real project; re-apply only the non-lint-only differences, each in-file edit with a one-line `// why` comment; move touch size and contrast into `app/app.css` variables or a `size` variant where the upstream file allows.
- [ ] **Step 4:** Exclude `app/components/ui` from Biome; `npm run check && npm run typecheck && npm run test:browser` pass, including Step 2's tests.
- [ ] **Step 5:** Commit `refactor(frontend): shadcn components back to upstream with the listed edits`.

### Task 6.2: Rules at a React app's level

**Files:** Modify: `biome.json`, `app/jsdoc.test.ts`, `app/architecture.test.ts`, `vitest.config.ts`, `.github/workflows/ci.yml`

- [ ] **Step 1:** `biome.json`: remove `noExcessiveLinesPerFunction` and `noMagicNumbers`; `maxAllowedComplexity: 15`; delete the per-feature `noRestrictedImports` overrides that encode the feature→feature allow-list, keeping one override for `app/features/**` banning `~/routes/**` and the shared-code override; keep `noRestrictedElements`, `noImportCycles` and the rest.
- [ ] **Step 2:** `app/architecture.test.ts`: delete `ALLOWED_FEATURE_IMPORTS` and its test; keep "features never import routes" and "shared never imports features or routes".
- [ ] **Step 3:** `app/jsdoc.test.ts`: check only `lib/` and `hooks/` (`CHECKED_DIRS = ["lib", "hooks"]` replacing `SKIPPED_DIRS`).
- [ ] **Step 4:** `vitest.config.ts`: `thresholds: { lines: 80, statements: 80 }`. CI frontend job runs `npm run test:coverage` instead of `npm run test:unit` (browser project included; install the Playwright shell first, as the browser job does — merge the two jobs).
- [ ] **Step 5:** CI as in the template: one `lint` job running `uv sync --all-packages --locked` then `uv run pre-commit run --all-files --show-diff-on-failure` replaces the per-tool ruff/pyrefly/lint-imports/biome/typecheck steps (test and coverage steps stay per project); a `docker` job builds `devops/docker/backend.Dockerfile` and `frontend.Dockerfile` with context `.` (no push); pre-commit gains `detect-private-key`. The pre-commit frontend hooks must run in CI (`npm ci` before pre-commit in the lint job).
- [ ] **Step 6:** `npm run check && npm run typecheck && npm run test:coverage && npm run api:check` pass; push and confirm the `lint` and `docker` jobs ran. Commit `chore(frontend,ci): rules at a React app's level; CI lint is pre-commit; image builds`.

### Task 6.3: Guide and AGENTS.md, every rule with its check

**Files:** Modify: `AGENTS.md`, `docs/engineering-guide.md`, `CLAUDE.md` (stays `@AGENTS.md`); Create: `docs/prompting-instruction.md` (copied verbatim from the template)
- Test: `devops/test_guide_rules.py`

- [ ] **Step 1: Failing test** `test_every_guide_rule_names_its_check`: every bullet and table row under the guide's rule sections ends with a bracketed check from the set `{import-linter, ruff <code>, pyrefly, biome, test_architecture, test_import_contracts, test_settings_sources, architecture.test, jsdoc.test, CI coverage, review}`. Run: FAIL on today's guide.
- [ ] **Step 2:** Rewrite the guide modelled on the template's: sections Reuse, Backend layers (the spec's table and diagram), Backend code, Settings (.env vs YAML rule), Frontend (the rule table's "Now" column), Tests, API. One line per rule ending in its check. `AGENTS.md`: project list with new paths, the Checks block above, three workflow rules (fix never suppress; run every changed project's checks; never loosen a contract), and "Writing or changing an LLM prompt: follow `docs/prompting-instruction.md`".
- [ ] **Step 3:** Test PASS; total length of `AGENTS.md` + guide ≤ the current 172 lines.
- [ ] **Step 4:** Commit `docs: short guide, every rule tied to its check`.

---

---

## Part 7 — template repository and the PR

Paths under `~/personal/resource/uv-monorepo-template` (its own git repository). Its
`AGENTS.md` says humans commit: leave these changes uncommitted and list them for the owner.

### Task 7.1: Template rules and guide synced from ViPharmind

**Files:**
- Modify: `AGENTS.md` (the `ignore_imports` bullet), `docs/engineering-guide.md` (every section), `services/*/pyproject.toml` (`markers = ["integration: needs a real database or network"]`, `addopts = ["-m", "not integration"]`)
- Create: `devops/test_guide_rules.py` (same test as ViPharmind Task 6.3, check set adapted: `import-linter`, `ruff <code>`, `pyrefly`, `pytest`, `test_architecture`, `CI coverage`, `review`)
- Test: `services/{catalog-service,order-service,import-worker}/tests/test_architecture.py::test_only_the_composition_root_is_ignored`

- [ ] **Step 1: Failing test** in each service:

```python
def test_only_the_composition_root_is_ignored() -> None:
    contracts = tomllib.loads(PYPROJECT.read_text())["tool"]["importlinter"][
        "contracts"
    ]
    ignored = [i for c in contracts for i in c.get("ignore_imports", [])]
    assert ignored == [f"{PACKAGE}.{ENTRY}.{ROOT} -> {PACKAGE}.infra.**"]
```

  with `ENTRY, ROOT` = `api, dependencies` for HTTP services and `worker, runner` for the
  worker. Run: PASS today (it pins the current state); it fails if anyone adds an ignore.
- [ ] **Step 2:** `AGENTS.md`: replace "fix the import, never loosen or `ignore_imports` a contract to make `lint-imports` pass" with "fix the import; never loosen a contract or add `ignore_imports` (the composition root's single entry is the only one)".
- [ ] **Step 3:** Guide: add `scripts/` to the layer diagram (`api | worker | scripts ──► application ──► domain ◄── infra`), the tree (`services/<name>/scripts/`) and the table (row: "Operations, one file per task, wires what it uses | any layer; nothing imports it"); a Rules bullet "No CLI inside the package: operations are `scripts/`"; in "Configuration and Docker" a bullet "Secrets and values that differ per deployment go in the root `.env`; values the same in every deployment go in a committed `settings.yaml` inside the package (pydantic-settings YAML source; environment overrides it)".
- [ ] **Step 4:** Guide additions, one line each with its check: async end to end, no blocking I/O on an async path `[ruff ASYNC]`; permissions checked in `application`, not only at the edge `[review]`; untyped third-party libraries get stubs in `typings/`, never a suppression `[pyrefly]`; real database or network only in tests marked `integration`, excluded by default `[pytest]`. Then bracket every existing rule with its check; `devops/test_guide_rules.py` passes.
- [ ] **Step 5:** Run the template's checks in every service (its `AGENTS.md` block): all pass.

### Task 7.2: Template errors as problem+json

**Files:** Modify: `services/{catalog-service,order-service}/src/*/api/app.py` (exception handlers), their `api/schemas.py` (a `Problem` response model for `responses=`), `docs/engineering-guide.md` "API"; Test: `services/{catalog-service,order-service}/tests/api/test_errors.py`

**Interfaces:** handlers map `NotFoundError` → 404, `InvalidInputError` → 422, `ServiceUnavailableError` → 503 (unchanged statuses) with body `{"type": "about:blank", "title": <HTTP phrase>, "status": <int>, "detail": <message>, "code": <ERROR_CODE>}` and `Content-Type: application/problem+json`; `code` is a class attribute `code: ClassVar[str]` on each `shared.exceptions` base and subclass (e.g. `ORDER_NOT_FOUND`).

- [ ] **Step 1: Failing tests** `test_not_found_is_problem_json` (status 404, content type, `code`), `test_invalid_input_is_problem_json` (422), `test_dependency_down_is_problem_json` (503). Run: FAIL.
- [ ] **Step 2:** Implement; update existing route tests that asserted `{"detail": ...}`; guide "API": problem+json with `code`, the extended status list (each used only when a service has the case).
- [ ] **Step 3:** Every service's checks pass. `git status` in the template lists only Task 7.1–7.2 files; leave them uncommitted.

### Task 7.3: Open the PR

- [ ] **Step 1:** Every Checks block passes; `git grep -n -i -E "paper[-_ ]?v2"` prints nothing; CI runs every job on the pushed branch.
- [ ] **Step 2:** Push `chore/repo-standardization` and open one PR. Body, in order: the owner's merge steps (Vercel Root Directories, Vercel variables to delete from Task 5.2, local `.env` merge command), then one section per stage listing what moved or changed, the shadcn difference list from Task 6.1, and the template changes left uncommitted. No attribution lines.

## Deviations from the spec (decided while planning)

- The spec's "no `Protocol` in `application`" test is dropped: `application/chat/nodes.py`
  declares `Node`, a typing helper for LangGraph nodes, not a port. The import-linter contract
  "infra depends only on domain and shared" enforces what that test was for (an adapter cannot
  implement an application-declared port without importing it).
- The spec's "a test loads settings the old way and the new way" is a verification step
  (Task 5.1 Step 3), not a permanent test: after Part 5 there is no old way to load.
- The optional "infra adapters are independent" contract is not added: the spec makes it
  conditional, and the builder adds it in Task 3.4 only if `lint-imports` passes with it
  unchanged code; otherwise the PR says it was left out.
- The guide is rewritten in Part 6 in one task rather than per stage, so each earlier stage only
  updates path mentions; its rules describe the finished state.
