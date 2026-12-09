# Engineering Guide

General rules for the backend (Clean Architecture), the frontend (feature-based) and offline
tooling (only "Reuse", names and "Tests" apply). Details live in the code. Every rule ends
with the check that enforces it; `[review]` means a person decides. `Entity` and `<feature>`
are placeholders.

## Reuse before writing

Take, in this order: what the repo already has, then the language or framework, then a popular
library, then your own code.

- A library needs ≥ 5,000 GitHub stars or ≥ 100,000 weekly downloads, a release in the last 12
  months and a compatible licence [review]
- UI comes from the component library (shadcn) before a hand-built widget [review]
- No raw `button`, `input`, `select`, `textarea`, `dialog`, `table`, `label` in feature or
  route code [biome]
- Validation with pydantic, HTTP with httpx; never hand-roll retries, parsing or dates [review]

## Backend layers

```
api | scripts ──► application | infra ──► domain ──► shared
```

| Layer | Holds | May import | Check |
|---|---|---|---|
| `shared` | settings, small types used by every layer | stdlib, pydantic | [import-linter] |
| `domain` | entities, rules, ports (`Protocol`), domain errors; no I/O | `shared` | [import-linter] |
| `application/<feature>/` | one service per feature, one public method per use case | `domain`, `shared` | [import-linter] |
| `infra` | adapters for ports (database, vector store, LLM, email) | `domain`, `shared`, drivers | [import-linter] |
| `api` | routers, schemas, error → HTTP, `api/composition/` (wiring) | all | [import-linter] |

- `application` and `infra` never import each other; adapters are built only in the
  composition root (`api/composition/`, scripts) [import-linter]
- `api` outside the composition root imports neither `infra` nor `domain` [import-linter]
- `domain` has no framework, SDK or driver; `application` reaches databases, SDKs and HTTP
  through ports declared in `domain` [import-linter]
- `application/<A>` never imports `application/<B>`; compose features in `api` [import-linter]
- Fix a broken contract by fixing the import; no contract uses `ignore_imports`
  [test_import_contracts]
- No CLI in the package: operations are scripts that take their wiring from the composition
  root [test_layout]
- No module-level state (clients, connections, caches, registries); module-level values are
  `UPPER_CASE` constants, type aliases or loggers [test_architecture]
- Async end to end; no blocking I/O on an async path [ruff ASYNC]
- Business errors subclass one application error base and leave the API as problem+json with
  a `code` [test_problem_details]

```python
# domain/<subdomain>/ports.py
class EntityRepository(Protocol):
    async def get(self, entity_id: UUID) -> Entity | None: ...


# application/<feature>/service.py
class EntityService:
    def __init__(self, repository: EntityRepository) -> None: ...


# composition root: build adapters, pass ports to the service
entities = EntityService(PostgresEntityRepository(sessions))
```

## Settings

- Secrets and per-deployment values live in the root `.env`, listed in `.env.example` [test_env_example]
- Values that are the same everywhere live in a committed `settings.yaml`, never a secret
  [test_settings_sources]
- Priority: init > environment > `.env` > `settings.yaml` > defaults [test_settings_sources]
- Business limits are named constants or policies in `domain`; no magic numbers in logic
  [ruff PLR2004]

## Backend code

- Python 3.12, types on every parameter and return [pyrefly]
- Google-style docstrings on public classes, functions and methods [ruff D]
- Complexity ≤ 10 and ≤ 40 statements per function [ruff C901, ruff PLR0915]
- Use cases and adapters are classes with dependencies in the constructor; module functions
  only for pure logic and entry points [review]
- Names: classes nouns, functions verbs, booleans `is_`/`has_`/`can_` [review]
- No `# noqa`, `# type: ignore`, `# pyrefly: ignore`, `biome-ignore`, `@ts-ignore`, no
  disabled rules: fix the code; a type stub fixes a library's typing [review]

## Frontend

- Routes are thin and compose features; each feature is `components`, `hooks`, `lib`
  [architecture.test]
- Shared code never imports features or routes; features never import routes
  [architecture.test, biome]
- Call the backend only through the generated client; regenerate it after an API change
  [review]
- The generated client matches `openapi.json` [CI]
- Every language defines the same i18n keys [resources.test]
- Every user-visible string goes through i18n; error text comes from the problem+json `code`
  [review]
- TypeScript strict, no `any`, no `!` [tsc, biome]
- JSDoc on every exported function, hook and type in `lib/` and `hooks/` [jsdoc.test]
- Complexity ≤ 15 and ≤ 4 parameters per function [biome]
- Upstream shadcn components change only through commented edits; do not restyle them to
  satisfy lint [review]

## Tests

- Python tests mirror `src/<package>/` under `tests/`; fakes instead of mocks; tests that need
  Docker are marked `integration` [review]
- Frontend tests sit beside the code; Playwright in `tests/e2e/` [architecture.test]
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
