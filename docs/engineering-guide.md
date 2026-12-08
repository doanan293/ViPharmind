# Engineering Guide

Rules for `services/backend/` (Clean Architecture), `services/frontend/` (feature-based) and
`lab/pharma-lab/` (offline tooling: its own one-way layers; only "Reuse", names and "Tests"
apply). Every rule ends with the check that enforces it; `[review]` means a person decides.
`Entity` and `<feature>` are placeholders.

## Reuse before writing

Take, in this order: what the repo already has, then the language or framework (stdlib,
FastAPI, pydantic, SQLAlchemy, React, React Router), then a popular library, then your own code.

- A library needs ≥ 5,000 GitHub stars or ≥ 100,000 weekly downloads, a release in the last 12
  months and a compatible licence [review]
- UI: shadcn first; check `npx shadcn@latest view <name>` before building a widget [review]
- No raw `button`, `input`, `select`, `textarea`, `dialog`, `table`, `label` in
  `app/features/` or `app/routes/` [biome]
- Python: validation with pydantic, HTTP with httpx; never hand-roll retries, parsing or dates
  [review]

## Backend layers

```
api | scripts ──► application | infra ──► domain ──► shared
```

| Layer | Holds | May import | Check |
|---|---|---|---|
| `shared` | `Settings`, small types used by every layer | stdlib, pydantic, pydantic-settings | [import-linter] |
| `domain` | entities, rules, ports (`Protocol`), domain errors; no I/O | `shared` | [import-linter] |
| `application/<feature>/` | `<Feature>Service`, one public method per use case | `domain`, `shared` | [import-linter] |
| `infra` | adapters for ports (Postgres, Qdrant, LLM, email, SMS) | `domain`, `shared`, drivers | [import-linter] |
| `api` | routers, schemas, error → HTTP, `api/composition/` (wiring) | all | [import-linter] |

- `application` and `infra` never import each other; wiring lives in `api/composition/` only
  [import-linter]
- `api` outside `api/composition/` imports neither `infra` nor `domain` [import-linter]
- `domain` has no framework, SDK or driver; `application` reaches databases, SDKs and HTTP
  through ports declared in `domain` [import-linter]
- `application/<A>` never imports `application/<B>`; compose features in `api` [import-linter]
- The package has no CLI: operations are `services/backend/scripts/*.py`, which take their
  wiring from `api.composition`; the lab wires the agent itself in `runtime/agent_wiring.py`,
  kept in step with the backend by a test [test_layout, test_agent_wiring_matches_backend]
- Fix a broken contract by fixing the import; no contract uses `ignore_imports`
  [test_import_contracts]
- Adapters are built only in `api/composition/`, scripts and the lab wiring; ports travel
  through constructors [review]
- No module-level state (clients, connections, caches, registries); module-level values are
  `UPPER_CASE` constants, type aliases or loggers [test_architecture]
- Async end to end; no blocking I/O on an async path [ruff ASYNC]
- Business errors subclass `application.errors.ApplicationError` and leave the API as
  problem+json with a `code` [test_problem_details]

```python
# domain/<subdomain>/ports.py
class EntityRepository(Protocol):
    async def get(self, entity_id: UUID) -> Entity | None: ...


# application/<feature>/service.py
class EntityService:
    def __init__(self, repository: EntityRepository) -> None: ...


# api/composition/: build adapters, pass ports to the service
entities = EntityService(PostgresEntityRepository(sessions))
```

## Settings

- Secrets and per-deployment values (endpoints, model ids) live in the root `.env`, `PHARMA_`
  prefix, listed in `.env.example`; never anywhere else [test_env_example]
- Values that are the same everywhere live in `services/backend/src/pharma_agent/settings.yaml`,
  never a secret [test_settings_sources]
- Priority: init > environment > `.env` > `settings.yaml` > defaults [test_settings_sources]
- Business limits are named constants or policies in `domain`; no magic numbers in logic
  [ruff PLR2004]

## Backend code

- Python 3.12, types on every parameter and return [pyrefly]
- Google-style docstrings on public classes, functions and methods [ruff D]
- Complexity ≤ 10 and ≤ 40 statements per function [ruff C901, ruff PLR0915]
- Use cases and adapters are classes with dependencies in the constructor; module functions
  only for pure logic, route handlers and LangGraph nodes [review]
- Names: classes nouns, functions verbs, booleans `is_`/`has_`/`can_` [review]
- No `# noqa`, `# type: ignore`, `# pyrefly: ignore`, `biome-ignore`, `@ts-ignore`, no
  disabled rules: fix the code; a type stub fixes a library's typing [review]

## Frontend

- `app/routes/` is thin and composes features [review]
- Each feature is `app/features/<feature>/{components,hooks,lib}` [architecture.test]
- Shared code (`api`, `components`, `hooks`, `i18n`, `lib`) never imports features or routes;
  features never import routes [architecture.test, biome]
- Call the backend only through `app/api/gen/`; after an API change run `npm run api:openapi`
  then `npx orval` [review]
- `npm run api:check` fails when the generated client differs from `openapi.json` [CI]
- `vi` and `en` define the same i18n keys [resources.test]
- Every user-visible string goes through i18n; error text comes from the problem+json `code`
  [review]
- TypeScript strict, no `any`, no `!` [tsc, biome]
- JSDoc on every exported function, hook and type in `lib/` and `hooks/` [jsdoc.test]
- Complexity ≤ 15 and ≤ 4 parameters per function [biome]
- `app/components/ui/` is upstream shadcn plus the commented edits (44 px touch sizes, brand
  contrast, `js-cookie` sidebar, i18n labels); do not restyle it to satisfy lint [review]

## Tests

- Python tests mirror `src/<package>/` under `tests/`; fakes in `tests/fakes.py` instead of
  mocks; tests that need Docker are marked `integration` [review]
- Frontend tests sit beside the code (`*.test.ts(x)`, `*.browser.test.tsx`); Playwright in
  `tests/e2e/` [architecture.test]
- Coverage ≥ 80%: backend over the whole suite, frontend by lines [CI coverage]
- Test names describe behaviour: `test_<behavior>`, `it("…")` [review]

## API

- REST + JSON under `/api/v1/`; errors are problem+json with a `code` [test_problem_details]
- Status: `201` created, `204` no content, `401` not signed in, `403` not allowed, `404` not
  found or hidden, `409` conflict, `413` too large, `422` invalid, `429` too many requests,
  `503` dependency down [review]
- Check permissions in `application`, not only in the UI [review]
- Each new endpoint: route docstring, request example, error statuses in OpenAPI [review]
- Secrets only in `.env`, never in the repository [gitleaks]
