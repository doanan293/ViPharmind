# Lab/production split, lab layout, review fixes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Backend and frontend hold production code only. The lab owns its experiments, does not import `pharma_agent`, and is laid out by workflow. The two sides meet only through `knowledge-bundle/v2`, which carries chunks and vectors. Every finding of the 2026-12-09 review is fixed.

**Architecture:** The lab first copies the backend code it uses into its new packages and runs on those copies. Bundle v2 then replaces chunk-on-import. Next the no-import contract is switched on, the backend drops the research code, the rest of the lab is moved, and the review appendix is fixed area by area. Every stage ends green on every changed project's checks.

**Tech Stack:** Python 3.12 uv workspace (FastAPI, pydantic(-settings), SQLAlchemy async, alembic, qdrant-client, langgraph, httpx, import-linter, ruff, pyrefly, pytest); lab typer CLI; React Router 8 + TanStack Query + Biome + Vitest + Playwright.

**Spec:** `docs/superpowers/specs/2026-12-09-lab-production-split-design.md`. Read it first: section numbers below (§4, §6, A1 …) point into it, and its Appendix A is the review list.

## Global Constraints

- No `ignore_imports`, `# noqa`, `# type: ignore`, `# pyrefly: ignore`, `biome-ignore`, `@ts-ignore`, disabled or loosened rules.
- Agents never run `git commit` or `git push`. A "Checkpoint" step means: stop, give the owner the commit message, and wait. No Co-Authored-By lines.
- Production retrieval and agent parameters do not change: hybrid RRF k=2, prefetch 50, candidate 20, rerank top 5, budget limits, guardrail thresholds.
- Production uses OpenRouter for every model. Lab experiments run self-hosted models on Kaggle. The one OpenRouter exception is the production-bundle embedding (`qwen/qwen3-embedding-8b`, 4096 dims).
- `lab/pharma-lab/data` is never regenerated or moved. Only the run directories are rewritten (Task 6).
- Never describe the research as paused or dropped in docs.
- Checks per project are the commands in `AGENTS.md`: backend coverage ≥ 80, frontend ≥ 80 lines.
- Backend docstrings follow Google style. Lab rules are §5.1.

## Review Focus

1. **A bundle chunk whose `embedding_text` was edited by hand** (sha no longer matches). Import must refuse with the chunk id and key, not store it. Pinned in Task 9.
2. **An import where vectors are partly in the bundle, partly in Qdrant and partly missing.** The preflight counts must match what is then embedded, and only missing chunks may reach the endpoint. Pinned in Task 10.
3. **An app-authored collection published with no bundle vectors.** It must still embed through the endpoint with no prompt. Pinned in Task 9.
4. **An old-format run directory opened after the migration.** The lab must fail with a message naming `tools/migrate_runs.py`, not a traceback. Pinned in Task 6.
5. **A deployment whose environment still sets a removed variable** (`PHARMA_RETRIEVAL__MODE`, a role `PROVIDER=systemone`). The backend must start and ignore it, while `sync_env.py` lists it as unmanaged. Pinned in Task 16.

---

## Lab file map (decided here; spec §5.2 left it to the plan)

The paths are under `lab/pharma-lab/src/pharma_lab/`. Tests move to the mirrored path under `tests/`. Moves use `git mv`. Task 17 moves whatever was not already moved by Tasks 1–5.

| Old | New |
|---|---|
| `config/*`, `hashing.py`, `cache/*`, `artifacts/*`, `evaluation/statistics.py` | `common/` (`common/config/`, `common/cache/`, `common/artifacts/`, `common/hashing.py`, `common/stats.py`) |
| `data_archive/*` | `archive/` (own layer next to `e2e`, because it reads the whole data layout) |
| `integrations/kaggle/*` (minus `e2e_stage.py`) | `kaggle/` |
| `integrations/kaggle/e2e_stage.py`, `e2e/kaggle_run.py`, `e2e/kaggle_launch.py`, `e2e/kaggle_shards.py`, `e2e/kernel_*.py`, `e2e/proxy_*.py` | `e2e/runs/kaggle/` |
| `runtime/*` (minus `agent_wiring.py`), `embeddings/*` | `models/` (`models/runtime/`, `models/embedding/`); LLM code copied in Task 2 lives in `models/llm/` |
| `corpus/*`, `orchestration/*` | `corpus/` (`sources/`, `processing/`, `validation/`, `canonical/`, `metadata/`, `crawling/`, `build.py` from `orchestration/build_corpus.py`, `preflight.py`, `validation_service.py`) |
| `bundle/*` | `bundle/` (plus `contract.py`, `files.py`, `chunker.py` from Task 1) |
| `evaluation/*` (minus `statistics.py`, `backend_retrieval.py`) | `retrieval/` (`retrieval/benchmark/`: `build_dataset`, `build_section_retrieval_eval`, `section_eval_schema`, `patient_query_generation`, `relevance_judgments`; `retrieval/runs/`: `run_workspace`, `variant_identity`, `retrieval_candidate_artifact`, `metrics_*`, `config_selection`; `retrieval/rerank/`: `rerank*`, `rerankers`, `local_rerank_benchmark`, `candidate_text`; `retrieval/queries/`: `query_embedding*`, `cached_query_embedder`, `preload_query_embeddings`; `retrieval/metrics.py` from `retrieval_metrics.py`; engine from Task 3 in `retrieval/engine/`) |
| `e2e/golden*.py`, `benchmark_*.py`, `conversational.py`, `sampling.py` | `e2e/golden/` |
| `e2e/executor.py`, `harness.py`, `configs.py`, `records.py`, `run_identity.py`, `work_state.py`, `recording_llm.py`, `llm_presets.py`, `pricing.py` | `e2e/runs/` |
| `e2e/judging/*`, `judge_follower.py`, `citation_analysis.py` | `e2e/judging/` |
| `e2e/report.py`, `compare.py`, `decision_metrics.py` | `e2e/reports/` |
| `e2e/decision_*.py`, `calibration*.py` | `e2e/calibration/` |
| backend agent copy (Task 4) | `agents/` (`routing/`, `react/`, `decision/`, `tools.py`, `core/` for shared domain: actions, budget, run, schemas, guardrail, conversation) |
| `cli/*` | `cli/` (unchanged; one command file per workflow) |

Import-linter layers for `pharma_lab` (exhaustive, top to bottom): `cli` · `e2e | archive` · `agents` · `retrieval` · `bundle` · `corpus` · `kaggle` · `models` · `common`.

---

## Stage 0 — the machine is ready for v2 (spec §8.1)

### Task 0: Readiness check for data, models and keys

**Files:**
- Create: `lab/pharma-lab/tools/check_readiness.py`, `lab/pharma-lab/tests/tools/test_check_readiness.py`
- Modify: `lab/pharma-lab/README.md` (one line pointing at the tool)

**Interfaces:**
- Produces: `Check(name: str, status: Literal["ok", "missing", "owner"], detail: str)`; `check_data(data_dir: Path) -> list[Check]`, `check_models(catalog: Sequence[ModelSpec], files_on_kaggle: Mapping[str, Mapping[str, int]]) -> list[Check]`, `check_keys(env: Mapping[str, str], proxy_credentials: Sequence[str]) -> list[Check]`; `main(argv) -> int` returns 1 when any check is `missing`, 0 otherwise. Secret values are never printed or logged, only "set" or "not set".

- [ ] **Step 1: Write the failing tests.**
  - `test_missing_golden_is_missing`: a data dir without `evaluation/e2e/golden_e2e.jsonl` gives a `missing` check naming that path.
  - `test_formulary_bundle_needs_sections_and_colloquial`: `corpus/formulary` without `sections.jsonl` is `missing`.
  - `test_model_size_must_match_catalog`: a Kaggle file listing with a different byte size for `qwen3.5-9b-q8_0.gguf` is `missing`.
  - `test_unset_openrouter_key_is_owner_action`: `OPENROUTER_API_KEY` absent gives status `owner`, and the detail never contains the key.
  - `test_claude_code_judge_needs_claude_binary_and_token`: no `claude` on PATH or no `CLAUDE_CODE_OAUTH_TOKEN` gives `owner`; the detail never contains the token.
- [ ] **Step 2: Run them.** `uv run pytest tests/tools/test_check_readiness.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The expected data files are the key artifacts of spec §8.1, resolved against `data/` with paths taken from `pharma_lab.config.paths`; models come from `runtime/catalog.py`; the Kaggle listing is read through the existing Kaggle API wrapper of the lab (`integrations/kaggle/api.py`) with the `acc1` profile; the Claude Code judge needs `claude` on PATH.
- [ ] **Step 4: Run the lab checks.** All pass.
- [ ] **Step 5: Run it for real** once `pharma-lab data pull` has finished (the controller starts the pull; it needs the owner's approval, already given on 2026-12-09, and no `--force`). Expected today: no `missing`; `owner` for `OPENROUTER_API_KEY`. Save the output in the PR notes.
- [ ] **Step 6: Commit** `feat(lab): readiness check for data, models and keys`.

## Stage 1 — the lab runs on its own copies

### Task 1: Bundle contract and chunker owned by the lab

**Files:**
- Create: `lab/pharma-lab/src/pharma_lab/bundle/contract.py` (from backend `domain/corpus/bundle.py`), `bundle/files.py` (from `infra/corpus/bundle_files.py`), `bundle/chunker.py` (from `domain/corpus/chunking.py` + `enrichment.py` + `identity.py` + the id functions `collection_id_for`, `document_id_for` from `domain/corpus/models.py`)
- Modify: every lab module and test listed under `bundle/`, `cli/commands/{bundle,evaluation,e2e}.py`, `evaluation/relevance_judgments.py`, `e2e/{decision_calibration,decision_probe,golden}.py` that imports `pharma_agent.domain.corpus.*` or `pharma_agent.infra.corpus.bundle_files`
- Create: `lab/pharma-lab/tests/fixtures/chunk_ids/formulary-sample.json`, `tests/bundle/test_chunker_ids.py`

**Interfaces:**
- Produces: `pharma_lab.bundle.chunker.chunk_document(document_id, document, sections, glossary, mappings, *, target_chars=4200, max_chars=5600, enrichment=True) -> list[ChunkDraft]`, `CHUNKER_VERSION`, `collection_id_for(key) -> UUID`, `document_id_for(collection_id, key) -> UUID`; `pharma_lab.bundle.files.read_bundle/write_bundle/read_bundle_embeddings/write_bundle_embeddings` with today's signatures.

- [ ] **Step 1: Freeze the expected chunk ids.** Use the backend chunker as it is today. Take a fixed sample of 50 documents (sorted keys, the first 25 drug monographs plus the first 25 leaflets) from `data/corpus/formulary`. Write `{document_key: [chunk_version_id, embedding_text_sha256, ...]}` to the fixture file. The fixture is checked into git (small); the script used to make it is not.
- [ ] **Step 2: Write the failing test** `test_lab_chunker_reproduces_frozen_ids`. It loads the fixture documents from a trimmed bundle fixture (`tests/fixtures/bundles/formulary-sample/`) and asserts that the lab `chunk_document` gives exactly the frozen ids and sha values, in order.
- [ ] **Step 3: Run it.** `uv run pytest tests/bundle/test_chunker_ids.py -q`. Expected: FAIL (`pharma_lab.bundle.chunker` missing).
- [ ] **Step 4: Copy the modules and rewrite the lab imports.** Keep the code byte-identical except for import paths. `DomainError` becomes a local `BundleError(Exception)`.
- [ ] **Step 5: Run the lab checks.** All pass, the new test included.
- [ ] **Step 6: Checkpoint.** Commit message: `refactor(lab): own copy of bundle contract and chunker`.

### Task 2: LLM clients owned by the lab

**Files:**
- Create: `lab/pharma-lab/src/pharma_lab/models/llm/{models.py,port.py,decision.py,openai_adapter.py,systemone.py,agent_model.py,client.py}`, copied from the backend `domain/llm/*`, `infra/llm/*` and `infra/openai_client.py`
- Create: `lab/pharma-lab/src/pharma_lab/common/settings.py`
- Modify: lab modules importing `pharma_agent.domain.llm.*`, `pharma_agent.infra.llm.*` or `pharma_agent.shared.settings` (`e2e/judging/*`, `e2e/recording_llm.py`, `e2e/golden_draft.py`, `e2e/run_identity.py`, `e2e/kaggle_shards.py`, `cli/commands/e2e.py`, `e2e/harness.py`)
- Test: `tests/common/test_settings.py`

**Interfaces:**
- Produces: `pharma_lab.common.settings.LabSettings`, a pydantic-settings model. It has the same nested shape as the subset of backend `Settings` the lab reads: `llm` (roles, endpoints, provider `openai|systemone`), `retrieval` (`mode`, `prefetch_k`, `rrf_k`, `candidate_k`, `embedding`, `rerank`), `qdrant`, `agent` (budget, guardrail thresholds), `langfuse`. Env prefix `LAB_`, nested delimiter `__`; it reads the root `.env`. The defaults are today's effective backend values (code defaults merged with `services/backend/src/pharma_agent/settings.yaml`).

- [ ] **Step 1: Write the failing test** `test_lab_settings_defaults_match_frozen_backend_values`. Assert `LabSettings()` (empty env) equals a dict frozen in the test: the effective values read once from backend `Settings()` today. At minimum it covers `retrieval.rrf_k == 2`, `prefetch_k == 50`, `candidate_k == 20`, `rerank.top_n == 5`, `rerank.max_candidates == 40`, and the budget and guard defaults. Also write `test_lab_settings_reads_lab_prefix`: `LAB_RETRIEVAL__RRF_K=60` gives 60, and `PHARMA_RETRIEVAL__RRF_K` is ignored.
- [ ] **Step 2: Run them.** Expected: FAIL (module missing).
- [ ] **Step 3: Copy the LLM modules and write `LabSettings`.** Rewrite the imports.
- [ ] **Step 4: Run the lab checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `refactor(lab): own LLM clients and settings`.

### Task 3: Retrieval engine owned by the lab, without Postgres

**Files:**
- Create: `lab/pharma-lab/src/pharma_lab/retrieval/engine/{models.py,evidence.py,ports.py,service.py,qdrant_retriever.py,qdrant_index.py,rerankers.py,bundle_reader.py,load_index.py}`
- Delete: `evaluation/backend_retrieval.py` and its test, once `cli/commands/retrieve.py` uses the engine
- Modify: `cli/commands/retrieve.py` (replace `--backend-env-file` with `--env-file` for `LabSettings`)
- Test: `tests/retrieval/engine/test_bundle_reader.py`, `test_qdrant_retriever.py` (fake Qdrant client, as the backend tests do), `test_load_index.py`

**Interfaces:**
- Consumes: Task 1 `read_bundle`, `chunk_document`; Task 2 `LabSettings`.
- Produces:
  - `BundleCorpusReader(bundle: KnowledgeBundle)` implementing `load_chunks(keys) -> list[ChunkRecord]` and `current_releases(keys) -> dict[UUID, UUID]`. The release id is `pharma_lab.common.identity.release_id_for_bundle(bundle_digest: str) -> UUID` (uuid5 of the digest in a lab namespace), created in this task and used by Task 6.
  - `load_index(bundle, vectors, *, client, model, dimension, alias) -> int` (points written). It writes the same collection layout as the backend: dense `dense_vector` cosine, sparse `bm25_sparse_vector` with IDF, `Qdrant/bm25`, payload `collection_id` (tenant index) and `release_ids`.
  - `QdrantRetriever.search_many(queries, top_k, scope=None)`, the same signature as the backend's. It keeps the three modes `hybrid|dense|bm25`.

- [ ] **Step 1: Write the failing tests.**
  - `test_bundle_reader_returns_chunks_for_known_keys`.
  - `test_load_index_writes_backend_layout`: the fake client receives `vectors_config` with the `dense_vector` cosine size from settings, a sparse IDF config, a tenant keyword index on `collection_id`, and payloads with `release_ids == [release_id_for_bundle(digest)]`.
  - `test_hybrid_query_uses_rrf_k_and_prefetch`: the RRF k and prefetch limit match settings.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Copy the backend retrieval domain and adapters.** Replace `PostgresCorpusReader` with `BundleCorpusReader`. Write `load_index` from the backend `QdrantVectorIndex` plus `IndexWriter`, keeping batch sizes.
- [ ] **Step 4: Point `pharma-lab retrieve` at the engine.** The engine reads chunk text from the bundle given by `--bundle` (default `data/corpus/formulary`) and Qdrant from `LabSettings.qdrant.url`.
- [ ] **Step 5: Run the lab checks.** All pass.
- [ ] **Step 6: Acceptance run (needs the local Qdrant).** `pharma-lab retrieve --run accept-hybrid --retriever hybrid --sample 400 --sample-seed 20261209` (and the same with `--retriever bm25`) against a collection filled by `load_index` from the GGUF 4B vectors. Compare `candidates.jsonl` with `data/evaluation/runs/hybrid-qwen4b-v3-p50-k20-rrf2` (resp. `bm25-v3-k20`) on the same 400 questions. Expected: identical chunk ids and order. Write any difference and its cause (HNSW tie or approximation) in the PR notes.
- [ ] **Step 7: Checkpoint.** Commit message: `refactor(lab): retrieval engine on Qdrant and the bundle, no Postgres`.

### Task 4: Agents owned by the lab

**Files:**
- Create: `lab/pharma-lab/src/pharma_lab/agents/core/*` (from backend `domain/agent/*` minus `react.py`, `domain/guardrail/*`, and the parts of `domain/conversation/*` the agent uses), `agents/routing/{graph.py,nodes.py,routing.py,runner.py,context.py,state.py}` (from `application/chat/*`, with `PipelineOptions` kept), `agents/react/{graph.py,agent.py,react.py}`, `agents/decision/` (Jev questions from `domain/agent/decisions.py`), `agents/tools.py`, `agents/wiring.py`
- Delete: `runtime/agent_wiring.py`, `tests/runtime/test_agent_wiring_matches_backend.py`
- Modify: `e2e/{configs,executor,decision_scoring,decision_calibration,report}.py`, `tests/e2e/*`
- Test: `tests/agents/test_wiring.py`; the existing `tests/e2e/test_executor.py` and `test_run_setup.py` keep passing after the import change

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces: `pharma_lab.agents.wiring.build_agent(settings: LabSettings, *, retrieval: RetrievalService, llm: LlmPort, decision: DecisionPort | None, graph: Literal["routing", "react"]) -> ChatTurnRunner`; `e2e.configs.graph_for(config)` returns lab graphs.

- [ ] **Step 1: Write the failing test** `test_build_agent_routing_matches_settings`. Build with a fake LLM and retrieval; assert the runner's budget, guard thresholds and retrieval config equal `LabSettings` values. Add `test_build_agent_react_uses_react_graph`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Copy and rewire.** Keep behaviour identical. `tests/e2e/test_executor.py` is the guard.
- [ ] **Step 4: Replay check.** Using `recording_llm`, replay the first 20 golden items of `data/evaluation/e2e/runs/e2e-gemini/full` with recorded responses. Assert the same action sequence per item (`tests/e2e/test_replay_full.py`, marked `integration`, reading the run dir when present and skipping otherwise).
- [ ] **Step 5: Run the lab checks.** All pass.
- [ ] **Step 6: Checkpoint.** Commit message: `refactor(lab): own routing, ReAct and decision agents`.

### Task 5: Kaggle e2e kernel ships the lab only

**Files:**
- Modify: `integrations/kaggle/kernels.py` (`backend_source_root` → `lab_source_root`: zip `lab/pharma-lab/src`), `e2e/kernel_worker.py` (drop `start_postgres`, `POSTGRES_DSN`, migrate and backend import; after Qdrant is up, call `load_index` from Task 3), `e2e/kernel_env.py` (emit `LAB_*` env, not `PHARMA_*`)
- Test: `tests/integrations/kaggle/test_kernels.py`, `tests/e2e/test_kernel_worker.py`, `test_kernel_env.py`, `tests/integrations/kaggle/test_no_external_exposure.py` (kept)

**Interfaces:**
- Consumes: Task 3 `load_index`, Task 4 `build_agent`.

- [ ] **Step 1: Write the failing tests.**
  - `test_kernel_bundle_contains_lab_source_not_backend`: the zip has `pharma_lab/` and no `pharma_agent/`.
  - `test_worker_phases_have_no_postgres`: the phase names are `qdrant`, `models`, `index`, `run`.
  - `test_kernel_env_uses_lab_prefix`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Kaggle workers still must not import `pharma_lab.common.config.paths` (keep that forbidden contract, with its path updated).
- [ ] **Step 4: Run the lab checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `refactor(lab): Kaggle kernel runs the lab agent without Postgres`.

### Task 6: New run identity and the one-time run migration

**Files:**
- Modify: `e2e/run_identity.py`, `evaluation/run_workspace.py`, `evaluation/variant_identity.py` (identity from `LabSettings`; `release_id` = `release_id_for_bundle(bundle_digest)`; `identity_version: 2`)
- Create: `lab/pharma-lab/tools/migrate_runs.py`, `lab/pharma-lab/tests/tools/test_migrate_runs.py`
- Consumes: Task 3 `common/identity.release_id_for_bundle`

**Interfaces:**
- Produces: `migrate_runs.py [--apply] [--root data]`. It prints one line per run: `run → identity v2 (release <old> → <new>)`. Without `--apply` it writes nothing. With `--apply` it rewrites `run.json` in place and keeps the old one as `run.v1.json` until Step 5.

- [ ] **Step 1: Write the failing tests.**
  - `test_migrate_rewrites_identity_and_keeps_artifacts`: on a fixture run dir, `run.json` gets `identity_version 2`, the new release id and lab-shaped settings; candidates, answers and metrics are byte-identical.
  - `test_migrate_dry_run_writes_nothing`.
  - `test_open_run_v1_names_migration_script`: opening a v1 `run.json` raises an error whose message contains `tools/migrate_runs.py` (Review Focus 4).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The old→new mapping is: backend settings keys → `LabSettings` keys; `qdrant_collection` kept; the Postgres `release_id` is replaced by `release_id_for_bundle(manifest digest of the run's bundle)`. The bundle digest comes from the bundle named in the run (`evaluation_path` / config).
- [ ] **Step 4: Run the migration.** Run it dry first, read the list, then `--apply`. Verify `uv run python tools/phase_d_tables.py` and `pharma-lab e2e report` for every e2e run print tables identical to their output before migration: save both outputs to the scratchpad and `diff` them, expecting an empty diff.
- [ ] **Step 5: Delete the `run.v1.json` files and update the archive** with `pharma-lab data push` (owner runs it if it needs Kaggle credentials).
- [ ] **Step 6: Checkpoint.** Commit message: `feat(lab): run identity v2 from the bundle; migrate old runs`.

## Stage 2 — knowledge-bundle v2

### Task 7: The lab writes bundle v2

**Files:**
- Modify: `bundle/contract.py` (`BUNDLE_SCHEMA_VERSION = "knowledge-bundle/v2"`, `CHUNKS_FILE = "chunks.jsonl"`, a `ChunkRecord` model), `bundle/export.py`, `bundle/files.py`
- Test: `tests/bundle/test_export.py`

**Interfaces:**
- Produces: `ChunkRecord` fields: `chunk_version_id: UUID`, `document_key: str`, `ordinal: int`, `section_keys: list[str]`, `headings: list[str]`, `start_page: int | None`, `end_page: int | None`, `context_header: str`, `chunk_text: str`, `embedding_text: str`, `embedding_text_sha256: str`, `colloquial: ColloquialMapping | None`, `term_annotations: list[TermAnnotation]` (exactly `ChunkDraft` minus nothing). The manifest gains `chunker_version: str`. `sections.jsonl` is dropped, because the backend table it fed is removed in Task 21 (D1); until then `build_snapshot` writes no section rows. The lab keeps sections in `rag-final` for its own use.

- [ ] **Step 1: Write the failing test** `test_export_writes_v2_chunks`: an exported sample bundle has `chunks.jsonl` whose records equal `chunk_document` output for each document, `manifest.schema_version == "knowledge-bundle/v2"`, and no `sections.jsonl`.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** Chunker switches (`target_chars`, `enrichment`) stay lab options of `bundle export` and are recorded in the manifest `chunker_version` string (for example `v3+t1+plain`).
- [ ] **Step 4: Run the lab checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `feat(lab): export knowledge-bundle v2 with chunks`.

### Task 8: `bundle embed --backend openrouter`

**Files:**
- Modify: `cli/commands/bundle.py` (`Backend` enum gains `OPENROUTER`), `embeddings/service.py` (an OpenAI-compatible remote path using `models/llm/client.py`)
- Test: `tests/bundle/test_embed.py`

**Interfaces:**
- Produces: `bundle embed --backend openrouter --model qwen/qwen3-embedding-8b --dimension 4096`. It reads `OPENROUTER_API_KEY` from the root `.env`, reuses the sha-keyed text-embedding cache, and writes `embeddings/qwen-qwen3-embedding-8b.jsonl` (`model_slug`).

- [ ] **Step 1: Write the failing tests.**
  - `test_openrouter_embed_only_calls_for_uncached_texts`: with a fake client, a second run makes 0 calls.
  - `test_openrouter_embed_rejects_wrong_dimension`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Batch 32 texts per request, run up to 4 requests concurrently, and rely on the openai SDK retries (no hand-written retry).
- [ ] **Step 4: Run the lab checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `feat(lab): embed a bundle with the production model through OpenRouter`.

### Task 9: The backend imports v2 chunks as they are

**Files:**
- Modify: backend `domain/corpus/bundle.py` (v2 only: `ChunkRecord`, `CHUNKS_FILE`; remove `SectionRecord` reading, `BundleChunking`), `infra/corpus/bundle_files.py`, `domain/corpus/models.py` (`build_snapshot` builds `ChunkVersion` from `ChunkRecord`, with no call to `chunk_document`), `domain/corpus/authoring.py` (it chunks with the backend chunker and builds `chunks`)
- Test: `tests/domain/corpus/test_bundle.py`, `test_corpus_models.py`, `tests/application/test_import_bundle.py`, `tests/application/test_publish_service.py`

**Interfaces:**
- Produces: `build_snapshot(bundle) -> CorpusSnapshot`, which raises `CorpusImportError` when `sha256(embedding_text) != embedding_text_sha256` or when `chunk_version_id` does not equal `identity.chunk_version_id(...)` recomputed from the record. The error lists up to 10 offending `document_key#ordinal`.

- [ ] **Step 1: Write the failing tests.**
  - `test_snapshot_takes_chunks_without_chunking`.
  - `test_snapshot_rejects_edited_embedding_text` (Review Focus 1).
  - `test_snapshot_rejects_wrong_chunk_id`.
  - `test_reader_rejects_v1_bundle_with_upgrade_hint`: the message names `pharma-lab bundle export`.
  - `test_authored_collection_publish_embeds_without_bundle_vectors` (Review Focus 3).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Update the backend test fixtures to v2 bundles (`tests/test_corpus_fixtures.py`).
- [ ] **Step 4: Run the backend checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `feat(backend): import knowledge-bundle v2 chunks as they are`.

### Task 10: Import preflight with an embedding estimate

**Files:**
- Modify: `application/corpus/import_bundle.py`, `application/corpus/indexing.py`, `services/backend/scripts/corpus.py`
- Test: `tests/application/test_import_bundle.py`, `tests/scripts/test_corpus.py`

**Interfaces:**
- Produces:
  - `ImportKnowledgeBundle.plan(bundle, *, embeddings) -> ImportPlan`, where `ImportPlan(chunks: int, from_bundle: int, in_index: int, to_embed: int, to_embed_tokens: int)`. Tokens are estimated as `ceil(len(embedding_text) / 3)` per text; name the constant `CHARS_PER_TOKEN_ESTIMATE = 3` in `domain/corpus`.
  - `scripts/corpus.py import` prints the plan. When `to_embed > 0` and no `--yes` is given, it asks `Embed N chunks (~T tokens) with <model>? [y/N]` and stops on anything but `y`. When `to_embed == 0` it never asks.

- [ ] **Step 1: Write the failing tests.**
  - `test_plan_counts_bundle_index_and_missing`: 3 chunks, 1 with a bundle vector, 1 already in the fake index, 1 missing → `(3, 1, 1, 1, …)`. Importing then calls the embedder once with exactly the missing text (Review Focus 2).
  - `test_script_asks_before_embedding_and_aborts_on_no`.
  - `test_script_yes_skips_prompt`.
  - `test_script_no_prompt_when_nothing_to_embed`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `plan` reuses `VectorIndex.existing_ids` and `bundle_vectors`.
- [ ] **Step 4: Run the backend checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `feat(backend): corpus import shows what it will embed and asks first`.

### Task 11: Re-export the bundles and accept the switch

**Files:** data only (`lab/pharma-lab/data/corpus/formulary`, the demo bundle read by `devops/compose/compose.demo.yaml`), plus the PR notes.

- [ ] **Step 1: Re-export as v2.** `pharma-lab bundle export` for `formulary`, then `bundle embed` for the GGUF models already present in the v1 bundle (cache hits only; verify 0 computed) and `bundle embed --backend openrouter --model qwen/qwen3-embedding-8b --dimension 4096`. The owner approves the OpenRouter spend first: the command prints the uncached count before calling.
- [ ] **Step 2: Local acceptance.**
  - On the local stack, which holds the v1 release, run `scripts/corpus.py import <formulary> --collection formulary --publish`. Expected plan: `to_embed 0`. The new release's chunk id set equals the previous release's.
  - Then do the same into an empty Qdrant with the production embedding settings. Expected: `from_bundle == chunks`, `to_embed 0`.
- [ ] **Step 3: Re-export the demo bundle the same way.** `compose.demo.yaml` comes up and the demo walkthrough (`npm run demo` in the frontend) passes.
- [ ] **Step 4: Checkpoint.** Data is gitignored; `pharma-lab data push` archives it. Commit message for any tracked manifest changes: `chore(lab): formulary and demo bundles as knowledge-bundle v2`.

## Stage 3 — the no-import contract

### Task 12: The lab cannot import `pharma_agent`

**Files:**
- Modify: `lab/pharma-lab/pyproject.toml` (drop `pharma-agent` from dependencies, `root_packages = ["pharma_lab"]`, remove the "wires the backend" contract; add a forbidden contract `pharma_lab` → `pharma_agent`, since import-linter can name an external package when `include_external_packages = true`)
- Delete: `tests/test_backend_public_api.py`
- Create: `tests/test_no_backend_import.py`

- [ ] **Step 1: Write the failing test** `test_no_file_imports_pharma_agent`. It greps `src/`, `tests/`, `tools/`, `demo/` and `experiments/` (once it exists) for `import pharma_agent` / `from pharma_agent`. Expected: none.
- [ ] **Step 2: Run it.** Expected: FAIL only if Tasks 1–6 left a straggler; fix the straggler.
- [ ] **Step 3: Update `pyproject.toml`.** Run `uv lock` from the root.
- [ ] **Step 4: Run the lab checks and the repo checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `chore(lab): no import of the backend, checked`.

## Stage 4 — the backend keeps production only

### Task 13: Remove ReAct

**Files:**
- Delete: `application/chat/react_graph.py`, `react_agent.py`, `domain/agent/react.py`, `infra/llm/agent_model.py` and their tests
- Modify: `application/chat/context.py` (`TurnDeps` loses `agent_model`), `routing.py`, `domain/agent/run.py` (drop `record_tool_searches` and the ReAct-only fields), `api/composition/agent.py`, `services/backend/pyproject.toml` (drop `langchain-openai`; drop `langchain` if `grep -rn "from langchain\b\|import langchain\b" src` finds nothing except `langchain_core`, which `langgraph` brings), `uv.lock`

- [ ] **Step 1: Write the failing test** in `tests/test_architecture.py`: `test_no_react_modules`. Assert these modules do not exist: `pharma_agent.application.chat.react_graph`, `react_agent`, `pharma_agent.domain.agent.react` and `pharma_agent.infra.llm.agent_model`; `langchain-openai` is not a dependency.
- [ ] **Step 2: Delete and adjust.** The chat API tests and the Playwright e2e keep passing unchanged.
- [ ] **Step 3: Run the backend checks.** All pass.
- [ ] **Step 4: Checkpoint.** Commit message: `refactor(backend): remove the ReAct research variant`.

### Task 14: Remove SystemOne

**Files:**
- Delete: `infra/llm/systemone_adapter.py`, `domain/llm/decision.py` (if only SystemOne and the decision questions use it; the production LLM judge stays) and their tests
- Modify: `shared/settings.py` (`Provider = Literal["openai"]` → remove the field; `systemone_roles` removed), `api/composition/agent.py`, `services/backend/pyproject.toml` (drop `typesafe-sdk`), `.env.example` (drop the commented `PROVIDER=systemone` line), `uv.lock`

- [ ] **Step 1: Add `test_no_systemone`** to `tests/test_architecture.py`; also assert no `typesafe` dependency in `pyproject.toml`.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Remove the module and the settings.** Guard and judge use their `openai` roles as in production.
- [ ] **Step 4: Run the backend checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `refactor(backend): remove the SystemOne decision adapter`.

### Task 15: One pipeline, no ablation switches

**Files:**
- Modify: `application/chat/context.py` (remove `PipelineOptions`; `TurnContext` loses `pipeline`), `application/chat/nodes.py`, `routing.py`, `runner.py`, `service.py`, `domain/agent/run.py` (remove fields only evaluation reads: for each field, grep `src` and `services/frontend/app/api/gen`, and keep it if the API, DB or tracing writes or reads it), `domain/corpus/bundle.py` remnants of `BundleChunking`
- Test: `tests/application/chat/*`

- [ ] **Step 1: Write the failing test** `test_turn_runs_full_pipeline`. With fakes, one turn calls guard, rephrase, search, judge and answer in that order. `PipelineOptions` is not importable from `pharma_agent.application.chat.context`.
- [ ] **Step 2: Run it.** Expected: FAIL on the import assertion.
- [ ] **Step 3: Remove the switches.** Every branch on an option keeps the production side: `rephrase=True`, `judge_refine=True`, `guard=True`, `history_query=False`, `refine_threshold=None`, `refine_mode="llm"`.
- [ ] **Step 4: Run the backend checks.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `refactor(backend): one production pipeline without ablation switches`.

### Task 16: Hybrid only; settings, env and Vercel clean-up

**Files:**
- Modify: `shared/settings.py` (remove `RetrievalSettings.mode`), `settings.yaml`, `infra/retrieval/qdrant_adapter.py` (hybrid only; `QdrantHybridRetriever` loses `mode`), `api/composition/agent.py` (remove the "public entry point for pharma-lab" docstring and any parameter only the lab passed, for example `embedder=` injection if tests do not need it; tests use `tests/fakes.py`), `.env.example`, `.env.production.example`, `devops/vercel/sync_env.py` (no code change expected; verify it reports unmanaged keys)
- Test: `tests/shared/test_settings.py`, `tests/infra/test_qdrant_adapter.py`, `devops` tests

- [ ] **Step 1: Write the failing tests.**
  - `test_settings_ignore_removed_env_vars`: with `PHARMA_RETRIEVAL__MODE=dense` and `PHARMA_LLM__ROLES__GUARDRAIL__PROVIDER=systemone` in the environment, `Settings()` loads and has no `mode` attribute (Review Focus 5). If the current config forbids extra env keys, set `extra="ignore"` for the environment source only; the YAML source stays `forbid` (spec repo rule: a settings file typo is an error).
  - `test_retriever_is_hybrid_only`.
  - A `sync_env` test: a Vercel key `PHARMA_RETRIEVAL__MODE` is listed as unmanaged.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Record in the PR notes the Vercel variables to delete: `PHARMA_RETRIEVAL__MODE` and any `PHARMA_LLM__ROLES__*__PROVIDER`.
- [ ] **Step 4: Run the backend checks, `uv run pytest devops -q`, and the frontend `api:check`.** All pass.
- [ ] **Step 5: Checkpoint.** Commit message: `refactor(backend): hybrid retrieval only; drop research settings`.

## Stage 5 — lab layout

### Task 17: Move the remaining lab packages; layers contract

**Files:** every move in the file map not done by Tasks 1–5; `lab/pharma-lab/pyproject.toml` (layers contract from the file map); `tests/test_layout.py` (expected top-level packages: `agents archive bundle cli common corpus e2e kaggle models retrieval`)

- [ ] **Step 1: Update `test_layout.py`** to the new package set. Run it. Expected: FAIL.
- [ ] **Step 2: Move with `git mv`, one package group at a time.** Rewrite imports (for example with `ruff check --fix` and a scripted `sed` per moved module), and run `uv run pytest -q` after each group.
- [ ] **Step 3: Replace the layers contract** with the one in the file map. Run `uv run lint-imports`. Expected: pass. Where a lower package imports a higher one, move the offending function down or into the flow that uses it; never add an exception.
- [ ] **Step 4: Run the lab checks.** All pass, and `pharma-lab --help` lists the same commands as before, and every subcommand's `--help` runs (a test iterating the typer app, covering the §5.4 flows).
- [ ] **Step 5: Checkpoint.** Commit message: `refactor(lab): packages by workflow`.

### Task 18: `experiments/`, lab rules, guides

**Files:**
- Create: `lab/pharma-lab/experiments/README.md` (the rules of §5.1–5.2 in a few lines and the path to promotion), `experiments/.gitkeep`
- Modify: `lab/pharma-lab/pyproject.toml` (ruff: `experiments/` gets default rules only via `[tool.ruff.lint.per-file-ignores]`, an existing mechanism, not a disabled rule set for package code; pyrefly `project-excludes = ["experiments"]`), `tests/test_layout.py` (`test_nothing_imports_experiments`: grep `src/` and `tests/` for `experiments`), `tests/test_no_backend_import.py` (covers `experiments/`), `lab/pharma-lab/README.md`, `docs/guides/*.md` (new commands: `--env-file`, `--bundle`, `--backend openrouter`, `LAB_*` env), root `.env.example` lab section (`LAB_*`, `OPENROUTER_API_KEY` note), `AGENTS.md` lab line if paths changed

- [ ] **Step 1: Write the failing test** `test_nothing_imports_experiments`. Run it. Expected: FAIL (it is new and the folder does not exist yet).
- [ ] **Step 2: Implement.** Run `uv run pytest tests/test_docs.py -q`, which checks guide command names.
- [ ] **Step 3: Run the lab checks and `uv run pre-commit run --all-files`.** All pass.
- [ ] **Step 4: Checkpoint.** Commit message: `docs(lab): experiments area, rules and guides for the new layout`.

## Stage 6 — review fixes (spec Appendix A)

Each task here follows the same cycle for every listed finding: write a test that reproduces it, see it fail, fix, see it pass. The test name describes the behaviour, for example `test_viewer_cannot_upload`. The finding ids are the spec's. A task ends with its project's checks and a checkpoint. The fix direction is in Appendix A; a different fix is fine if it gives the target behaviour.

### Task 19: Accounts and auth — A2, A6, B1, B3

**Files:** `application/account/service.py`, `domain/account/ports.py` (`PasswordHasher` methods become `async`), `infra/auth/passwords.py` (`asyncio.to_thread`), `api/auth/users.py`, `api/dependencies.py`, `application/access/service.py`; tests under `tests/application/account/`, `tests/api/`, `tests/infra/auth/`

Pinned behaviours:
- After `change_password`, `sessions.for_user(user_id)` contains only the current session.
- The 6th wrong current password inside the login window raises `RateLimited`, using the existing login limiter key.
- `get_session` used by fastapi-users is closed before the chat stream starts: an API test opens a stream with a fake LLM that waits, and asserts the pool's checked-out count is 1 during the stream.
- `hash` and `verify` run off the loop: a test asserts `asyncio.to_thread` is used, by patching it.
- Building an actor issues ≤ 3 queries: count with a SQLAlchemy event listener in an integration test.

### Task 20: Organizations, invitations, admin — A3, A4, A5, A7, C3, B4 (org/admin parts)

**Files:** `application/organizations/{service,invitations}.py`, `application/admin/service.py`, `application/audit/service.py`, `api/routers/{admin,collections}.py`, `domain/organizations/ports.py` (`owner_count` inside a tx with `FOR UPDATE`, `member_counts(ids) -> dict`), `domain/account/ports.py` (`get_many(ids)`), `infra/persistence/postgres/{organization,invitation,account}_repository.py`, `application/shared/limits.py` (`take_all`); tests mirror

Pinned behaviours:
- Two concurrent demotions of the two owners: exactly one succeeds and the other raises `LastOwner` (integration test with two sessions).
- `PATCH /admin/organizations/{id}` with only `collection_quota` keeps `text_quota_bytes`.
- A collection PATCH whose second change is forbidden changes nothing.
- If the invitation audit insert fails, no email is sent and the limiter slots are released.
- Listing orgs, invitations and audit runs a constant number of queries per page.

### Task 21: Corpus application and persistence — A1, A8, A9, A10, A12, A15, B2, B4 (corpus parts), B7, B8, C2, D1, D3

**Files:** `application/corpus/{collections,content,jobs,service}.py`, `application/corpus/access.py` (new `CollectionAccess`: `visible`, `writable`, `event`), `api/routers/documents.py`, `api/composition/container.py` (dispatcher drain on the exit stack, timeout 30 s, named constant), `infra/persistence/postgres/{corpus_repository,source_repository,ingest_job_repository,corpus_tables,tables}.py`, a new alembic migration (indexes of B2; drop `corpus.sections` and `ix_chunk_versions_embedding_text_sha256`; replace the `release_chunks` index), `infra/retrieval/qdrant_index.py` (drop the `document_id` payload index); tests mirror

Pinned behaviours:
- A viewer gets 403 on upload. A body larger than `MAX_UPLOAD_BYTES` gets 413 without the handler reading the file (test with a streaming body and a counter).
- A stale job's runner cannot overwrite a newer job's status (compare-and-set returns false and the runner stops).
- Publishing into a deleted collection raises and leaves `current_release_id` null.
- Concurrent creates at quota − 1 create exactly one.
- An FK violation on job insert maps to 404, not 409.
- `list_documents` does not select `markdown` (assert on the compiled SQL).
- Purge of one collection does not touch others' rows (integration test).
- Collection delete purges once.
- `gc` lists releases once.
- The migration upgrades and downgrades on the test database.

### Task 22: Retrieval, LLM and composition — A13, A14, A16, B5, B6, B9, C1, C6, D2

**Files:** `infra/retrieval/{qdrant_adapter,qdrant_index,llama_cpp_reranker,postgres_corpus}.py`, `infra/retrieval/embedder.py` (new home of `OpenAiEmbedder`), `infra/llm/openai_adapter.py`, `infra/notifications/email.py`, `api/composition/{agent,container,corpus,accounts,organizations,notifications}.py`, `api/composition/clients.py` (new: one factory per external client, each registered on the exit stack), `api/dependencies.py`, `api/composition/container.py` (required fields); tests mirror

Pinned behaviours:
- A search of 3 queries makes exactly 1 Qdrant call (`query_batch_points`), and the hybrid request carries the filter only in the prefetches.
- `load_chunks` is called only for the capped pool (≤ `max_candidates` keys).
- When the alias points at another collection, `ensure_collection` switches it in one `update_collection_aliases` call.
- A cancelled answer stream closes the OpenAI stream (the fake stream's `close` is called).
- A reranker payload with a non-dict item returns the valid items.
- One API process builds one Qdrant client, one embedding client and one email `httpx.AsyncClient`, all closed on shutdown (composition test counts constructions).
- The collection metadata check exists in one function, used by both the retriever and the index.

### Task 23: Agent and API remainder — A11, A17, A18, A19, C4, C5, C7, D4, D5

**Files:** `application/chat/nodes.py`, `api/ui_stream.py` (reset event), `domain/agent/run.py`, `domain/llm/models.py` (`LlmUsage.normalized`), `api/errors.py`, `api/routers/health.py`, `api/pagination.py` (new: `Cursor`, `PageSize`, `MAX_PAGE_SIZE`, `no_content`), `infra/persistence/postgres/{keyset.py (new),conversation_repository,citation_reader,feedback_repository,account_repository}.py`, `infra/jobs/{inline,inprocess}.py` (retry via `tenacity`, which passes the reuse bar of the guide; add it to `pyproject.toml`), `application/maintenance/` (moved from `api/composition/maintenance.py`, behind a `SessionCleaner` port in `domain`), `domain/corpus/policy.py` / `domain/agent/policy.py` (named constants of D5), `services/frontend` stream handling of the reset event; tests mirror

Pinned behaviours:
- After a mid-stream LLM error, the stored message equals what the client rendered after the reset (API stream test).
- With `max_llm_calls = 3` and 2 calls left, the run does not choose REFINE.
- `InvalidCode`, `InvalidCredentials`, `CurrentPasswordInvalid` → 422; `QuotaExceeded` → 409; an unmapped `ApplicationError` → 500 (problem+json `code` unchanged).
- `/health` returns within 3 s when Qdrant hangs, and a second call within 5 s reuses the result.
- `MAINTENANCE` cleanup uses the pool (no `psycopg.connect` in `src`; test greps).
- Frontend: the reset event clears the partial answer before the fallback (test beside `use-pharma-chat`).

### Task 24: Frontend correctness — A20–A29

**Files:** `services/frontend/app/root.tsx`, `app/api/query-client.ts` (`createQueryClient()` per request on the server, a singleton in the browser), `features/chat/components/{NewChat,SourcesPopover,MessageActions}.tsx`, `features/chat/hooks/use-stream-problem-handler.ts`, `features/collections/components/PublishButton.tsx`, `components/query-boundary.tsx` (new) used by the ~17 lists in Appendix A A23, `react-router.config.ts` + theme script for public pages, `features/legal/components/LegalPage.tsx`, `lib/theme.server.ts`, `routes/app/layout.tsx`; tests beside each file

Pinned behaviours:
- Two server renders do not share a cache (render twice, assert distinct clients).
- A double submit in `NewChat` creates one conversation. A scope-save failure retried reuses the same id.
- A failing job GET stops polling and shows the translated error.
- Each listed list shows an alert with retry on error.
- Stream problems show the `code` text.
- Rapid scope picks end with the server holding the last pick, and hidden ids survive.
- A public prerendered page applies a saved dark theme before paint.
- The legal date is the same under `TZ=America/Los_Angeles` and UTC.
- A clipboard failure shows a toast.
- A production server without `THEME_COOKIE_SECRET` fails to start.
- `requireUser` runs once per navigation, and an expired session redirects.

### Task 25: Frontend performance and duplication — B10–B14, C8, D6

**Files:** `features/chat/hooks/{use-pharma-chat,use-chat-session}.ts`, `features/chat/components/{ChatSession,MessageParts}.tsx`, `i18n/config.ts`, `app.css` → chat feature CSS import, `root.tsx` (skip i18n for `/api/`), `lib/paging.ts` (`cursorPaging`, `flattenPages`), `hooks/use-error-toast.ts`, `hooks/use-formatters.ts`, `features/collections/hooks/use-editable-rows.ts`, `components/full-page-spinner.tsx`, `features/legal/lib/public-page-loader.ts`, `components/resend-code-button.tsx`, `components/ui/sidebar.tsx` cookie (read in the layout as `defaultOpen`), `api/http-status.ts`, i18n `organizations.json` (en, vi), `features/admin/components/section-cards.tsx` (moved); tests beside

Pinned behaviours:
- Streaming one chunk re-renders only the last message (React Profiler count in a browser test).
- Finishing an answer in an existing titled conversation does not refetch the sidebar.
- The landing route's CSS chunk does not contain `katex`, and the entry chunk loads one language (build-output test in `tests/`, or an assertion in a Vitest build script).
- `/api/*` requests do not init i18n.
- The sidebar's collapsed state survives a reload.
- The JSDoc test passes for the new hooks and lib functions.
- `resources.test` passes with the new interpolated key in both languages.

### Task 25a: `--llm codex` preset for the Kaggle kernel (spec §8.1)

**Files:**
- Modify: `lab/pharma-lab/src/pharma_lab/e2e/llm_presets.py` (add `"codex"`; remove `"gemini"` and `"opus"`), `lab/pharma-lab/src/pharma_lab/cli/commands/e2e.py` (`--llm` help text and validation), the credential-kind filter so only `codex` files are uploaded; tests next to each.

**Interfaces:**
- Produces: preset `codex` with model id read from config (`LAB_CODEX_MODEL`), request concurrency cap taken from the existing proxy limit table (start at 2).

- [ ] **Step 1: Failing tests:** `test_codex_preset_uploads_only_codex_credentials`, `test_gemini_and_opus_presets_are_rejected`, `test_codex_requires_with_proxy_credentials`.
- [ ] **Step 2: Implement** by reusing the `opus` preset path.
- [ ] **Step 3: Check the model id.** Start the proxy locally, list `/v1/models`, and record whether `GPT Luna` is served for the credential; stop and report to the owner if it is not.
- [ ] **Step 4: Lab checks; commit** `feat(lab): codex preset for the Kaggle e2e kernel`.

### Task 25b: Judge v2 interface and Claude Code spike (spec §8.1)

**Files:**
- Create: `lab/pharma-lab/src/pharma_lab/agents/judge/` modules `port.py`, `openai_compatible.py`, `claude_code.py`; tests under `tests/agents/judge/`
- Modify: the e2e judge command to select the judge by config (`--judge-backend openai|claude-code`)

**Interfaces:**
- Produces: `JudgeBackend` Protocol with `async def complete(self, prompt: str, schema: dict) -> JudgeCall`; `JudgeCall(text: str, input_tokens: int, output_tokens: int, reasoning_tokens: int, cost_usd: float, seconds: float, model: str)`.

- [ ] **Step 1: Failing tests** with a fake `claude` executable on PATH that prints the JSON `claude -p --output-format json` returns: `test_claude_code_judge_parses_tokens_and_cost`, `test_claude_code_judge_runs_in_empty_dir_without_tools`, `test_claude_code_judge_failure_is_error_not_zero_score`, `test_openai_judge_matches_existing_judge_output`.
- [ ] **Step 2: Implement** both backends; the Claude Code one runs `claude -p` in a fresh empty temp directory with tools disabled and no session persistence; judge prompts are written new for v2 (not copied from v1) and follow `docs/prompting-instruction.md`.
- [ ] **Step 3: Spike.** Judge 50 golden items with `claude-code`; write `data/evaluation/e2e/judge-spike.md` with call count, tokens, cost, seconds, subscription limit hit or not, agreement with the pharmacist labels. Stop and report to the owner; the owner decides whole matrix or partial.
- [ ] **Step 4: Run the lab checks; commit** `feat(lab): judge v2 interface with Claude Code backend`.

## Stage 7 — docs and final check

### Task 26: Docs say what the code does

**Files:**
- `docs/superpowers/specs/2026-11-15-backend-agent-api-design.md`, `2026-11-15-corpus-data-pipeline-design.md`, `2026-11-15-evaluation-design.md`, `2026-12-08-repo-standardization-design.md`: add a first line `> Phần <X> được thay bởi 2026-12-09-lab-production-split-design.md.` naming the replaced sections.
- `README.md`, `devops/README.md` (runbook: corpus import with the preflight and `--yes`; embed the bundle with OpenRouter before a production import), `services/backend` and `services/frontend` READMEs where they mention ReAct, SystemOne or bundle v1.

- [ ] **Step 1: Check for stale mentions.** `git grep -n -i -E "react_graph|systemone|knowledge-bundle/v1|PipelineOptions|backend_retrieval|agent_wiring" -- ':!docs/superpowers/specs/2026-1[01]*' ':!docs/superpowers/plans'` should print nothing outside the lab, and in the lab only its own modules.
- [ ] **Step 2: Check the research wording.** `git grep -n -i -E "tạm dừng|bỏ cùng bài|đã bỏ cùng" -- docs` prints only the Qdrant Free and Kaggle exit-code lines.
- [ ] **Step 3: Checkpoint.** Commit message: `docs: lab and production split, bundle v2, runbook`.

### Task 27: Whole-branch verification

- [ ] **Step 1: Run every check.** Run every check in `AGENTS.md` for backend, frontend, lab and repo. Paste the outputs into the PR notes.
- [ ] **Step 2: Grep the backend.** `grep -rn -E "react|systemone|typesafe|langchain_openai|PipelineOptions" services/backend/src` prints nothing relevant: a word match inside unrelated text gets reviewed by eye.
- [ ] **Step 3: Re-run the acceptance checks.** Re-run Task 11 Step 2 (0 embeddings), Task 3 Step 6 (candidates), Task 6 Step 4 (tables) and the frontend Playwright e2e (`npm run test:e2e` with the stack).
- [ ] **Step 4: Request a whole-branch review** with superpowers:requesting-code-review. Then hand over to the owner with the PR notes: Vercel variables to delete, the OpenRouter embedding spend, and the run migration result.
