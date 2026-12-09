# Tách lab khỏi production, bố cục lại lab, sửa các lỗi review (design)

Ngày: 2026-12-09. Nhánh `v2.0.0`. Quyết định trong hội thoại với chủ dự án; *(my call)* là quyết định
người viết đưa ra lúc viết, chủ dự án kiểm lại; *(builder's call)* để người lập plan và làm quyết định.
Một spec, một plan cho cả ba phần (chủ dự án, 2026-12-09).

## 1. Ý định

Backend và frontend chỉ còn code production: đúng một giải pháp đã chọn, viết theo rule của repo, gọi
model qua endpoint OpenAI-compatible (rerank qua `POST /v1/rerank` vì OpenAI không có chuẩn rerank).
Lab là nơi khám phá, thoải mái, không import code production. Khi lab tìm ra giải pháp tốt hơn, backend
viết lại giải pháp đó theo chuẩn repo. Ranh giới giữa hai bên là dữ liệu (knowledge bundle), không phải
code dùng chung. Cùng lúc: lab được bố cục lại cho rõ ràng mà vẫn dễ thử nghiệm, và các lỗi của đợt
review toàn bộ `services/` (2026-12-09) được sửa.

Nghiên cứu vẫn đang chạy (Jev làm judge có hiệu chỉnh, cổng retrieve-more, Pareto chất lượng/độ trễ/chi
phí, workflow so với ReAct, D2, D4, D5): mọi luồng đó chuyển sang lab và phải chạy được tiếp.

**Thay đổi quyết định cũ:** spec `2026-12-08-repo-standardization-design.md` có anti-goal "lab đánh giá
đúng agent production" (lab nối dây agent của backend, test so khớp wiring). Quyết định này thay thế nó:
lab giữ bản agent riêng. Phép so sánh workflow/ReAct vẫn công bằng vì cả hai pipeline nằm trong lab,
cùng công cụ và cùng interface gọi model (research findings §3: chỉ vòng điều khiển khác nhau).

## 2. Mục tiêu

1. Backend chỉ giữ pipeline production: routing agentic (guard → rephrase → hybrid search → rerank →
   judge/refine → answer), retrieval hybrid, các role LLM qua OpenAI-compatible.
2. Lab không import `pharma_agent` (kể cả test), được máy kiểm.
3. Bundle `knowledge-bundle/v2` chở chunk và vector; backend import chunk nguyên trạng, không chia lại,
   nên không bao giờ embed lại vì chunker hai bên lệch nhau.
4. Lab bố cục theo luồng công việc, ba luật cứng, vùng `experiments/` tự do.
5. Sửa mọi mục của Phụ lục A (trừ các mục biến mất cùng code bị gỡ ở mục 4).

## 3. Không làm, và thất bại dù chạy được

Không làm:
- Đổi hành vi người dùng thấy hay contract API, trừ các sửa lỗi ghi ở Phụ lục A (ví dụ mã lỗi đúng hơn).
- Đổi tham số retrieval/agent production (hybrid RRF k=2, prefetch 50, candidate 20, rerank top 5, budget).
- Lab gọi backend qua HTTP để đo production (có thể làm sau, không thuộc spec này).
- Chạy lại thí nghiệm hay đổi số trong `docs/report/`.

Thất bại dù chạy được:
- Import corpus `formulary` hiện tại bằng bundle v2 phải embed lại dù chỉ một chunk (production đã giữ
  đủ vector trong Qdrant).
- Một luồng lab đang dùng (mục 5.4) không chạy được nữa, hoặc dựng lại được run cũ nhưng ra số khác.
- Nới rule backend, thêm `ignore_imports`, `# noqa`, `# type: ignore`, tắt rule để qua check.
- Code nghiên cứu (biến thể, công tắc ablation) còn trong backend "để sau dùng".
- Chữ "tạm dừng/đã bỏ" về phần nghiên cứu xuất hiện lại trong docs.

## 4. Backend: chỉ còn production

Gỡ khỏi `services/backend`:

| Gỡ | Chỗ |
|---|---|
| Graph ReAct và agent của nó | `application/chat/react_graph.py`, `react_agent.py`, `domain/agent/react.py`, phần ReAct trong `routing.py`/`run.py` (`record_tool_searches`, …) |
| Model chat LangChain cho ReAct | `infra/llm/agent_model.py`, `agent_model` trong `TurnDeps` và composition, dependency `langchain-openai` (và `langchain` nếu không còn ai dùng *(builder's call)*); `langgraph` ở lại vì graph routing dùng |
| Decision model Jev/SystemOne | `infra/llm/systemone_adapter.py`, `domain/llm/decision.py` nếu chỉ SystemOne dùng, provider `systemone` trong settings, dependency `typesafe-sdk`; guard và judge production dùng role LLM `openai` như hiện nay |
| Công tắc ablation | `PipelineOptions` (`rephrase`, `judge_refine`, `guard`, `history_query`, `refine_threshold`, `refine_mode`): pipeline chạy đúng cấu hình production, không có cờ |
| Mode retrieval khác hybrid | `RetrievalSettings.mode` (`dense`, `bm25`): chỉ hybrid |
| Tham số chunking nghiên cứu trong bundle | `BundleChunking.enrichment`, `target_chars`/`max_chars` của bundle (D2, D7): bundle v2 đã chở chunk |
| Lối vào cho lab | `RetrievalStack`/`build_retrieval_service` dạng "public entry point for pharma-lab", chú thích và trường chỉ evaluation đọc (`AgentRun` ghi cho judge đo, …) nếu production không đọc *(builder's call từng trường, tiêu chí: production có đọc không)* |
| Thứ chỉ test dùng | `FakeEmbedder`, alias Qdrant riêng của server E2E Playwright: chuyển sang `tests/` (hoặc fixture của server E2E), không nằm trong `src` |

Giữ: chunker của backend (`domain/corpus/chunking.py`) chỉ cho tài liệu người dùng soạn hoặc upload
trong app; enrichment production (header, tên dân gian, chú thích thuật ngữ) vẫn bật cố định.

Settings: gỡ các field trên khỏi `Settings`, `settings.yaml`, `.env.example`, `.env.production.example`;
`devops/vercel/sync_env.py` báo biến trên Vercel không còn quản lý (như hiện có). PR ghi danh sách biến
chủ dự án nên xóa trên Vercel. Các spec hiện hành mô tả phần bị gỡ (`2026-11-15-backend-agent-api-design.md`
§ReAct/Jev, `2026-11-15-corpus-data-pipeline-design.md` §bundle v1, `2026-11-15-evaluation-design.md`
§lab dùng backend) nhận một dòng đầu "phần X được thay bởi spec 2026-12-09" *(my call)*.

## 5. Lab: tách hẳn, bố cục theo luồng

### 5.1 Ba luật cứng (máy kiểm)

1. Không import `pharma_agent` ở `src/` lẫn `tests/` [import-linter, contract forbidden].
2. Không vòng import; các luồng chỉ import theo chiều dữ liệu chảy (bảng 5.2) [import-linter layers].
3. Kết quả đưa vào paper có run identity (`run.json`) để dựng lại được [test hiện có của run identity].

Còn lại là quy ước. Package chính: ruff như hiện nay của lab, pyrefly chỉ báo lỗi kiểu, không đòi
docstring, cho phép hàm module, không giới hạn độ phức tạp. Test bắt buộc chỉ cho thứ mà sai sẽ làm sai
kết quả: metric, thống kê, run identity, hợp đồng bundle, chunk id.

### 5.2 Bố cục đích

```
lab/pharma-lab/
  src/pharma_lab/
    common/      config, paths, env, cache, jsonl io, hashing, file locks, thống kê
    kaggle/      client, kernels, scheduler, workers, quota, checkpoints   (từ integrations/kaggle)
    models/      client OpenAI-compatible, adapter LLM, Jev/SystemOne, reranker client, embedder,
                 profile/catalog/server llama.cpp (từ runtime/)
    corpus/      sources/ (crawl, pdf, html) → processing/ → validation/   (ra rag-final)
    bundle/      contract knowledge-bundle v2 (bản của lab), chunker, export, embed
    retrieval/   index Qdrant của lab, retriever hybrid/dense/bm25, rerank, metrics, runs, chọn cấu hình
    agents/      tools (search), routing/ (bản lab của pipeline production), react/, decision/ (Jev gate)
    e2e/         golden/, runs/ (executor, harness, kernel Kaggle), judging/, reports/
    cli/         một file lệnh mỗi luồng
  experiments/   mỗi ý tưởng một thư mục (vd 2026-12-jev-gate/); không package nào import vào
  tests/         mirror src/pharma_lab
  tools/ demo/ data/ docs/
```

Chiều import: `common` ← `kaggle`, `models` ← `corpus` ← `bundle` ← `retrieval` ← `agents` ← `e2e` ←
`cli` (mũi tên: bên phải được import bên trái; mọi luồng được import `common`, `kaggle`, `models`).
`experiments/` nằm ngoài package: được import mọi thứ trong `pharma_lab`, không ai import nó, chỉ ruff
mặc định, không pyrefly, không test bắt buộc; luật 1 vẫn áp dụng *(builder's call: kiểm bằng ruff
`banned-api`/grep test nếu import-linter không phủ được thư mục ngoài package)*.

Đường "lên chính thức": thí nghiệm thành luồng chạy lặp lại hoặc vào paper thì chuyển vào package tương
ứng kèm test phần tính số. Giải pháp thắng hẳn thì backend viết lại theo chuẩn repo.

Mỗi file hiện có của lab đến đúng một chỗ trong bố cục trên; plan liệt kê bảng ánh xạ file cũ → mới
*(builder's call cho từng file)*. Module của thí nghiệm đã xong nhưng còn dữ liệu được tham chiếu (vd
`decision_probe`, `benchmark_repair`, `golden_draft`) vẫn giữ trong package tương ứng; chỉ xóa module
không còn lệnh CLI, test hay tài liệu nào gọi *(builder's call, liệt kê trong PR)*.

### 5.3 Code lab mang sang từ backend

Lab copy (rồi sở hữu, sửa tự do) phần nó đang import từ backend, đặt vào bố cục 5.2:

| Từ backend | Đến lab |
|---|---|
| `domain/corpus/bundle.py`, `infra/corpus/bundle_files.py`, `domain/corpus/chunking.py`, `identity.py`, `enrichment.py`, `models.py` (phần id) | `bundle/` (contract v2 + chunker có các công tắc nghiên cứu `target_chars`, `enrichment`) |
| `application/chat/*` (graph routing, nodes, runner, context có `PipelineOptions`), `react_graph`, `react_agent`, `domain/agent/*`, `domain/guardrail/*`, `domain/conversation/*` phần agent dùng | `agents/` |
| `domain/llm/*`, `infra/llm/openai_adapter.py`, `systemone_adapter.py`, `agent_model.py`, `infra/openai_client.py` | `models/` |
| `domain/retrieval/*`, `infra/retrieval/qdrant_adapter.py`, `qdrant_index.py`, `llama_cpp_reranker.py`, `rerankers.py` | `retrieval/` |
| `shared/settings.py` phần lab dùng | `common/config` (settings riêng của lab, prefix env riêng *(builder's call)*) |

Lab không dùng Postgres: chunk text đọc từ bundle (bộ nhớ hoặc file), Qdrant chỉ giữ vector và payload
lọc collection. Index Qdrant của lab dựng đúng như hiện nay (cùng tên vector, BM25 `Qdrant/bm25` với
IDF, cosine, cùng payload index lọc) để số đo không đổi. Kernel Kaggle e2e: zip source của lab thay cho
source backend, không cài Postgres, không chạy migrate/import của backend; nạp bundle vào Qdrant trong
kernel bằng index của lab.

Run cũ (chủ dự án, 2026-12-09): mọi run dưới `data/evaluation/runs/` và `data/evaluation/e2e/runs/` được
chuyển sang identity mới của lab (`run.json` mới; `release_id` lấy từ digest bundle thay cho UUID
Postgres; settings theo dạng của lab), giữ nguyên candidates, rerank, answers, metrics, reports; xong thì
xóa bản cũ. Chuyển đổi là một script một lần trong `tools/`, có chế độ chạy thử, và kiểm rằng
`tools/phase_d_tables.py` cùng `e2e report` cho ra đúng bảng như trước *(my call: chuyển định dạng, không
chạy lại model)*. Sau đó `data push` cập nhật archive.

Gỡ: `runtime/agent_wiring.py` (thay bằng wiring trong `agents/`), `tests/runtime/test_agent_wiring_matches_backend.py`,
`tests/test_backend_public_api.py`, `evaluation/backend_retrieval.py` (thay bằng retriever của lab).
`pharma-lab/pyproject.toml` bỏ `pharma_agent` khỏi `root_packages` và dependency. Lab vẫn là member
của uv workspace (một `uv.lock`) *(my call: đơn giản hơn tách lock; luật 1 chặn import)*.

### 5.4 Luồng lab phải còn chạy

build corpus (`source crawl`, `build`, `validate`), `bundle export/embed` (Kaggle và local),
`evaluation build`, `embed queries`, `retrieve` (bm25, dense, hybrid; thay `--backend-env-file`),
`rerank`, `metrics` (kể cả `select`, `--gold-only`), `e2e` (mọi cấu hình trong `e2e/configs.py`, kể cả
`react`, `closed-book`, Jev), golden (generate, audit, pharmacist-*), calibration/decision, `data`
push/pull, `doctor`, `kaggle`, `tools/phase_d_tables.py`, demo. Guide trong `lab/pharma-lab/docs/guides/`
và README cập nhật theo lệnh và bố cục mới.

## 6. Bundle `knowledge-bundle/v2`

- Thêm `chunks.jsonl`: mỗi dòng một chunk với đúng các trường backend lưu cho một chunk version
  (`chunk_version_id`, `document_id`, `ordinal`, `section_keys`, `headings`, `start_page`, `end_page`,
  `context_header`, `chunk_text`, `colloquial`, `term_annotations`, `embedding_text_sha256`, …) và
  `embedding_text` *(builder's call danh sách trường chính xác, tiêu chí: đủ để backend ghi bảng corpus
  không cần chunker)*. Giữ `documents.jsonl`, glossary, colloquial; `sections.jsonl` chỉ giữ nếu backend
  còn đọc (review thấy bảng `corpus.sections` không ai đọc, xem Phụ lục A D-1).
- `embeddings/<model_slug>.jsonl` như v1 (theo `embedding_text_sha256`), tùy chọn. Production không dùng
  model llama.cpp (chủ dự án, 2026-12-09): production embed bằng model của endpoint production
  (hiện `qwen/qwen3-embedding-8b` qua OpenRouter), nên vector GGUF trong bundle chỉ phục vụ lab và stack
  local cùng model.
- Production dùng OpenRouter cho mọi model (LLM, embedding, reranker; chủ dự án, 2026-12-09). Trước khi
  import lên production, lab embed bundle một lần bằng đúng model embedding production qua OpenRouter
  (`bundle embed --backend openrouter`, model và số chiều lấy từ cấu hình production, cache theo sha như
  các backend embed khác) và ghi vào `embeddings/<model_slug>.jsonl`. Đây là ngoại lệ duy nhất của quy
  ước "thí nghiệm chạy model trên Kaggle": nó không phải thí nghiệm mà là chuẩn bị dữ liệu production.
  Nhờ vậy mọi stack (production, Qdrant mới, demo, staging) import với 0 lời gọi embedding, và chi phí
  embed biết trước khi lên production.
- Backend import kiểm `sha256(embedding_text)` khớp và chunk id đúng theo `identity.py` (sai thì từ chối,
  để citation bền vững) *(my call)*. Vector của mỗi chunk lấy theo thứ tự (chủ dự án, 2026-12-09):
  1. vector trong bundle của đúng model và số chiều đang cấu hình;
  2. vector Qdrant đang giữ cho cùng `chunk_version_id` trong collection của model đó (dùng được qua
     mọi release, vì chunk id là uuid5 của nội dung);
  3. còn thiếu mới embed qua endpoint production.
  Chunker không còn chạy lúc import nên chunker lệch không bao giờ sinh bước 3; bước 3 chỉ là chunk mới
  thật hoặc đổi model.
- Trước khi ghi, script import (`services/backend/scripts/`) in số chunk phải embed ở bước 3 và ước tính
  token/chi phí, rồi chờ xác nhận (cờ `--yes` cho chạy không tương tác) *(builder's call cách ước tính
  giá; giá theo bảng giá của model trong settings hoặc chỉ in số token nếu không có giá)*. Publish từ app
  (tài liệu người dùng) không hỏi, như hiện nay, vì quota đã giới hạn.
- Tài liệu người dùng soạn trong app: backend tự chia chunk bằng chunker của nó rồi đi qua cùng đường
  import (dựng bundle v2 trong bộ nhớ, embed qua endpoint như hiện nay) — chi phí này là bình thường,
  không thuộc "embed lại".
- Backend chỉ đọc v2 *(my call)*. Bundle phải xuất lại dạng v2: `formulary` và bundle stack demo
  (`compose.demo.yaml`) *(my call)*. Bundle nghiên cứu (`formulary-plain`, `formulary-sections`, …) chỉ chạy
  trong lab, backend không đọc; lab xuất lại khi cần.
- Lần chuyển đầu: chunker của lab là bản copy đúng chunker hiện tại, nên chunk id và sha giữ nguyên;
  import v2 của `formulary` vào stack có release v1 phải báo 0 chunk cần embed ở bước 3 và cùng tập chunk
  id với release hiện tại (kiểm thử chấp nhận).

## 7. Sửa lỗi review

Mọi mục Phụ lục A được sửa, theo quy trình test tái hiện trước rồi sửa (frontend: test cạnh code). Mục
đánh dấu *(moot)* biến mất cùng code gỡ ở mục 4, không sửa. Cách sửa trong Phụ lục là đề xuất; người làm
đổi được nếu giữ đúng hành vi mục tiêu.

## 8. Giao hàng và kiểm thử chấp nhận

Một nhánh từ `v2.0.0`, nhiều giai đoạn, mỗi giai đoạn qua check của mọi project bị đổi (lệnh ở `AGENTS.md`)
và kết thúc bằng điểm commit (người commit là chủ dự án). Thứ tự *(my call)*:

1. Lab copy code backend vào bố cục mới, chạy trên bản copy (vẫn qua test cũ), bỏ Postgres.
2. Bundle v2: lab xuất, backend đọc; kiểm thử chấp nhận chuyển đổi không embed lại.
3. Contract "lab không import `pharma_agent`" bật; gỡ wiring/test so khớp cũ.
4. Backend gỡ phần ở mục 4.
5. Bố cục lại phần còn lại của lab, `experiments/`, contract chiều luồng, guide.
6. Sửa Phụ lục A (backend, rồi frontend).
7. Docs: dòng "được thay bởi" ở các spec cũ, README, guide, `.env.example`, danh sách biến Vercel.

Chấp nhận:
- `tools/check_readiness.py` không còn dòng `missing`; dòng `owner` được liệt kê trong PR.
- Check của backend, frontend, lab, repo đều qua; coverage backend ≥ 80, frontend ≥ 80 dòng.
- `grep -rn pharma_agent lab/` không có kết quả trong code; contract import-linter của lab xanh.
- Backend không còn `react`, `systemone`, `typesafe`, `langchain_openai`, `PipelineOptions`, mode
  `dense`/`bm25`.
- Bundle v2 `formulary` import vào stack local đã có release v1: 0 chunk phải embed, chunk id trùng
  release hiện tại; script import in số chunk/ước tính trước khi ghi.
- Bundle `formulary` có vector `qwen/qwen3-embedding-8b` (OpenRouter) cho mọi chunk; import vào Qdrant
  trống với cấu hình production không gọi endpoint embedding lần nào.
- Mọi run cũ đã chuyển sang identity mới, `phase_d_tables.py` và `e2e report` ra bảng y như trước.
- Retrieval lab: chạy lại `hybrid-qwen4b-v3-p50-k20-rrf2` (và `bm25-v3-k20`) trên mẫu 400 câu cố định
  bằng cache query sẵn có, danh sách candidate trùng `candidates.jsonl` của run cũ (sai khác chỉ do
  HNSW xấp xỉ được ghi lại và giải thích) *(builder's call cỡ mẫu và seed)*.
- E2E lab: test executor/harness hiện có chạy trên bản agent của lab; một lượt replay bằng
  `recording_llm` của một run cũ cho cùng chuỗi action.
- E2E Playwright của frontend vẫn đạt.

### 8.1 Dữ liệu, model và khoá để chạy tiếp v2 (kiểm 2026-12-09)

Nghiên cứu v2 chạy tiếp ngay sau khi tách xong (ma trận A1–A4, B, C, D6, E1–E5, H và D2, D4, D5 của
spec bài mở rộng; thứ tự A1, A2 rồi A3, A4 rồi B rồi C rồi D6, E). Máy phải có đủ những thứ dưới đây
trước khi giai đoạn 1 bắt đầu, vì Task 1, 3, 4, 6 và 11 cần dữ liệu thật:

| Cần | Cho | Nguồn | Trạng thái 2026-12-09 |
|---|---|---|---|
| Dữ liệu `lab/pharma-lab/data` đầy đủ: bundle `formulary` (`sections.jsonl`, `colloquial_mappings.json`, embeddings 5 model), benchmark 10.000 câu, `golden_e2e.jsonl` (sha `1dae2820…`), `calibration/judge_set.jsonl`, `guard_set.jsonl`, cache `text_embeddings`, `query_embeddings`, `rerank_scores` (D2: 156.961/199.400 cặp) | mọi việc | `data pull` từ Kaggle `doanvanan0209/vipharmind-data-v2` (6,8 GB, manifest 2026-11-15, 3.036 file); 120 file sinh sau ngày đó nằm sẵn trên máy | đang tải, owner đã cho phép (không `--force`) |
| Model self-host cho thí nghiệm: 10 GGUF q8_0 của catalog và Qwen3.5-9B | mọi run Kaggle | dataset Kaggle `doanvanan0209/vector-cache-gguf-*` | có đủ; kiểm tên file và `byte_size` khớp `runtime/catalog.py` (vd Qwen3.5-9B 9.527.502.048) |
| GGUF trên máy | chỉ demo local và chạy CPU: `qwen3-embedding-4b`, `qwen3-reranker-4b-vimed`, `qwen3-reranker-0.6b-vimed` | `devops/fetch-models.sh` hoặc `kaggle datasets download` | không cần cho giai đoạn 1–7; tải khi owner muốn demo local |
| Quota Kaggle | run e2e, rerank D2 | 3 tài khoản `acc1`–`acc3` | 30 giờ mỗi tài khoản, đầy, đặt lại 2026-12-12 |
| `OPENROUTER_API_KEY` trong `.env` | Jev (A3, A4, B, H, E5) và embed bundle production (Task 8, 11) | owner cấp | **chưa có**: việc của owner |
| Đường gọi model: **thực nghiệm chính dùng GPT Luna qua `cli-proxy-api` với credential `codex`, chạy trong kernel Kaggle** cùng reranker GPU, embedding và Postgres/Qdrant của kernel (`--llm codex --with-proxy-credentials`); Gemini (nếu cần) qua OpenRouter; judge v2 bằng Claude Code ở máy owner | A1, A2, C và mọi lần chấm | credential `codex` đã có trong volume `vipharmind_cli_proxy_auth`; khoá OpenRouter do owner cấp | Quyết định của owner 2026-12-09, owner chấp nhận rủi ro: điều khoản OpenAI không cấm rõ nhưng chưa nói rõ, từng có ca ban Codex. Giữ các biện pháp đã có: dataset private, xoá sau lượt chạy, proxy chỉ nghe `127.0.0.1`, giới hạn request đồng thời. `--llm gemini` và `--llm opus` bị bỏ. Cần thêm preset `codex` (hiện chỉ có `qwen`, `gemini`, `opus`) và xác nhận id model `GPT Luna` có trên gói của credential qua `/v1/models` |
| Volume Docker `vipharmind`, `vipharmind-demo`, `vipharmind-eval` | backend và demo | máy | có (lab không dùng Postgres sau Task 3) |

**Judge v2 (quyết định của owner 2026-12-09).** Judge là một thiết kế mới, không dùng lại judge v1.
Lab có một giao diện judge chọn bằng cấu hình: `openai-compatible` (OpenRouter) hoặc `claude-code`
(chạy `claude -p` trong thư mục trống, tắt công cụ, đọc JSON có số token vào, ra, reasoning và chi phí
của từng lượt). Mỗi lượt gọi được ghi cùng token và giá để báo cáo chi phí. Trước khi dùng cho cả ma trận,
chạy thử 50 câu bằng `claude-code` và đo số lượt gọi, token, giây, độ khớp với nhãn dược sĩ và hạn mức gói
thuê bao; kết quả quyết định dùng cho toàn bộ hay một phần. Rủi ro đã nêu cho owner: điều khoản không viết
rõ về chấm hàng loạt bằng gói thuê bao; golden v4 do Claude duyệt nên bài ghi thiên vị tự ưu ái vào phần
hạn chế. Model nào đi đường nào là cấu hình, không cứng trong code.

`tools/check_readiness.py` (Task 0 của plan) in bảng này từ trạng thái thật của máy: mỗi dòng `ok`,
`missing` (lab hoặc dữ liệu thiếu, phải sửa) hoặc `owner` (cần owner cấp khoá/credential). Chạy lại sau
mỗi lần owner cấp thứ còn thiếu.

## 9. Ràng buộc

- Python 3.12, uv workspace một lock; rule repo ở `AGENTS.md`, `docs/engineering-guide.md`.
- Không commit/push, không bỏ qua hook; không dòng Co-Authored-By.
- `lab/pharma-lab/data` (gitignored, lớn) không tạo lại, không di chuyển; chỉ run được chuyển định dạng
  (mục 5.3).
- Prompt LLM có đổi thì theo `docs/prompting-instruction.md` (spec này không chủ đích đổi prompt).
- Số liệu paper lấy từ `docs/report/`.

## 10. Để lại cho người làm

Bảng ánh xạ file lab cũ → mới; danh sách trường `chunks.jsonl`; prefix env của lab; cách kiểm luật 1 cho
`experiments/`; trường evaluation nào trong `AgentRun` bỏ; chia giai đoạn nhỏ hơn nếu cần.

## Phụ lục A. Kết quả review `services/` (2026-12-09)

✔ = đã đọc code xác nhận khi review. Đường dẫn backend tính từ `services/backend/src/pharma_agent/`,
frontend từ `services/frontend/app/`.

### A. Lỗi, bảo mật

| # | Chỗ | Vấn đề → hướng sửa |
|---|---|---|
| A1 ✔ | `api/routers/documents.py:73` | Upload chỉ kiểm quyền đọc; nạp cả danh sách tài liệu; file spool hết trước khi kiểm cỡ → use case kiểm quyền ghi, giới hạn cỡ body trước khi parse |
| A2 ✔ | `application/account/service.py:636` | Đổi mật khẩu không thu hồi phiên khác; kiểm mật khẩu cũ không giới hạn → `delete_all(keep=current)`, dùng limiter đăng nhập |
| A3 ✔ | `application/organizations/service.py:225` | Đếm owner ngoài transaction, có thể còn 0 owner → kiểm trong tx có khóa hoặc UPDATE/DELETE có điều kiện; dùng kết quả `remove_member` |
| A4 ✔ | `api/routers/admin.py:43,129` | PATCH tổ chức xóa quota không gửi → gộp theo `model_fields_set` |
| A5 | `api/routers/admin.py:84`, `collections.py:78` | PATCH gồm nhiều lời gọi, mỗi cái một tx → một use case `update` một tx |
| A6 | `api/auth/users.py:380` | Session auth giữ kết nối suốt SSE → `Depends(..., scope="function")` hoặc đóng sau khi nạp user |
| A7 | `application/organizations/invitations.py:351,428` | Gửi email trước audit/commit; không trả limiter khi lỗi → ghi trước, gửi cuối; trả limiter |
| A8 | `application/corpus/jobs.py:175-287` | Job bị coi là treo vẫn chạy song song job mới, ghi đè trạng thái → compare-and-set theo `(id, status, attempts)` |
| A9 | `infra/persistence/postgres/corpus_repository.py:451` | `publish()` không kiểm `deleted_at` → thêm điều kiện, không khớp thì lỗi |
| A10 | `api/composition/container.py:154-198` | Job in-process không được chờ/hủy khi tắt → drain có timeout trên exit stack |
| A11 | `application/chat/nodes.py:382-417` | Lỗi giữa stream: client thấy phần đầu + fallback, DB chỉ lưu fallback → sự kiện reset trước fallback hoặc lưu đúng thứ đã stream |
| A12 | `application/corpus/collections.py:338`, `content.py:233` | Quota kiểm ngoài tx → kiểm trong tx có khóa |
| A13 | `infra/retrieval/qdrant_index.py:269` | Alias trỏ collection cũ khi đổi model → so `collection_name`, đổi alias nguyên tử |
| A14 ✔ | `infra/llm/openai_adapter.py:128` | Stream LLM không đóng khi hủy → `async with` |
| A15 | `infra/.../ingest_job_repository.py:96`, `source_repository.py:112` | Mọi IntegrityError thành 409 → xét tên constraint |
| A16 | `infra/retrieval/llama_cpp_reranker.py:77` | Payload sai dạng → 500 → bỏ qua phần tử không phải dict |
| A17 | `domain/agent/run.py:27,224` | REFINE cần 3 lời gọi nhưng kiểm 2 → kiểm 3 (2 khi bỏ judge) |
| A18 | `api/errors.py:135` | ApplicationError chưa map rơi về 400 → map rõ (422 cho mã/mật khẩu sai, quota), mặc định 500 |
| A19 | `api/routers/health.py:28` | `/health` công khai, không timeout từng check, không cache → `wait_for` ~2 s, cache vài giây |
| A20 ✔ | `api/query-client.ts:73`, `root.tsx:91` | QueryClient chung mọi request SSR, gcTime ∞ trên server → client mới mỗi request ở server |
| A21 ✔ | `features/chat/components/NewChat.tsx:33-70` | Gửi hai lần tạo 2 conversation; lưu scope lỗi để lại conversation rỗng → một trạng thái `starting`, dùng lại id |
| A22 ✔ | `features/collections/components/PublishButton.tsx:60` | GET job lỗi thì poll mãi, nút khóa; hiện text lỗi thô → dừng khi lỗi, `apiErrorMessage` |
| A23 | ~17 danh sách (admin, organizations, collections, settings) | Không có trạng thái lỗi → một `QueryBoundary` dùng chung (spinner, alert theo `code`, thử lại) |
| A24 | `features/chat/hooks/use-stream-problem-handler.ts:46` | Hiện `detail` của backend → chỉ `apiErrorMessage` theo `code` |
| A25 | `features/chat/components/SourcesPopover.tsx:78,155` | PATCH song song không thứ tự; collection bị gỡ chia sẻ âm thầm rơi khỏi scope → nối tiếp/debounce, giữ id ẩn |
| A26 | `react-router.config.ts:5` | Trang prerender mất theme đã chọn → theme đọc được phía client cho trang public, hoặc bỏ prerender *(builder's call)* |
| A27 | `features/legal/components/LegalPage.tsx:27`, `chat/components/MessageActions.tsx:50` | Ngày không timezone gây lệch hydrate; lỗi clipboard bị nuốt → `timeZone: "UTC"`, toast lỗi |
| A28 | `lib/theme.server.ts:22` | Thiếu `THEME_COOKIE_SECRET` dùng secret công khai → lỗi lúc khởi động ở production |
| A29 | `routes/app/layout.tsx:14` | `requireUser` chạy hai lần; `ensureQueryData` bỏ qua staleTime → middleware giữ, loader đọc kết quả, `fetchQuery` |

### B. Hiệu năng

| # | Chỗ | Vấn đề → hướng sửa |
|---|---|---|
| B1 ✔ | `infra/auth/passwords.py` | Argon2 đồng bộ trên event loop → port async, `asyncio.to_thread` |
| B2 ✔ | `infra/persistence/postgres/tables.py` + migration | Thiếu index: `access_tokens(user_id, created_at)`, `feedback(message_id)`, `organization_invitations(organization_id)`, `user(created_at,id)`, `organizations(created_at,id)`, `release_chunks(document_id)` (thay index `(release_id, document_id, ordinal)` không ai dùng) |
| B3 | `api/dependencies.py:125` | Token → user → user lần nữa → membership, tuần tự → dựng Actor từ user đã nạp, membership song song |
| B4 | `application/corpus/collections.py:204,238`, `jobs.py:237`, `organizations/invitations.py:178`, `audit/service.py:67`, `organizations/service.py:93`, `admin/service.py:250` | N+1 theo dòng → method port theo lô |
| B5 | `infra/retrieval/qdrant_adapter.py` | Mỗi query một request Qdrant → `query_batch_points`; hybrid lọc release hai lần → chỉ lọc ở prefetch |
| B6 | `infra/retrieval/postgres_corpus.py` | Nạp text mọi candidate trước khi cắt còn 40 → cắt trước khi nạp *(builder's call nếu đổi port)* |
| B7 | `infra/.../source_repository.py:69` | `list_documents` nạp cả `markdown` → chỉ cột metadata |
| B8 | `infra/.../corpus_repository.py:177,522` | Xóa từng dòng với savepoint; `purge_retired` quét cả corpus → `DELETE … NOT EXISTS`; giới hạn theo collection |
| B9 | `api/composition/*`, `infra/notifications/email.py:68` | Nhiều client mỗi process (Qdrant ×2, embedding ×2, httpx mới mỗi email, AsyncOpenAI không đóng) → một client mỗi loại, đóng khi tắt |
| B10 | `features/chat/hooks/use-pharma-chat.ts:98` | Invalidate cả sidebar sau mỗi câu trả lời → chỉ khi cần, còn lại patch cache |
| B11 | `features/chat/components/ChatSession.tsx`, `hooks/use-chat-session.ts` | Mỗi chunk render lại cả thread → `memo(MessageParts)`, `retry` ổn định |
| B12 | `i18n/config.ts` | Hai ngôn ngữ × 11 namespace trong bundle đầu → nạp động ngôn ngữ đang dùng |
| B13 | `app.css:6-7` | CSS KaTeX + streamdown toàn cục → import trong feature chat |
| B14 | `root.tsx:184` | Middleware i18n chạy cho mọi request `/api/*` → bỏ qua đường proxy |

### C. Trùng lặp

| # | Chỗ → một chỗ chung |
|---|---|
| C1 | Composition: `AsyncQdrantClient` ×3, `build_async_openai`+`OpenAiEmbedder` ×3, `Database(...)` ×3, `build_email_sender` ×2 → factory một chỗ, client dùng chung trong process |
| C2 | `application/corpus/{collections,content,jobs}.py`: `_visible`, `_writable`, dựng audit event; tra tổ chức ×3 (`organizations/service.py:66`, `invitations.py:125`, `audit/service.py:119`) → helper truy cập collection/tổ chức |
| C3 | "Lấy đủ limit hoặc trả" ×2 (`account/service.py:214`, `invitations.py:293`), `HOUR` ×2, tên hiển thị fallback ×2 → `take_all`, `AccountUser.label` |
| C4 | Chuẩn hóa usage token ×2 (`react_agent.py:329` *(moot)*, `openai_adapter.py:167`) → trong `LlmUsage` |
| C5 | Infra: `_uuid` ×3, điều kiện keyset ×5, lọc owner ×2, `AccountAdmin.get` trùng `AccountRepository.get`, mapper `_collection` ×2 (một bản thiếu `owner_organization_id`), vòng retry viết tay ×2 (`jobs/inline.py:46`, `inprocess.py:46`) → helper chung; retry dùng thư viện (tenacity) theo rule repo |
| C6 | Kiểm metadata collection Qdrant ×2 (`qdrant_adapter.verify_collection`, `qdrant_index._verify_metadata`); `OpenAiEmbedder` nằm trong `qdrant_adapter.py` → một hàm; embedder ra module riêng |
| C7 | API: `Cursor`/`PageSize`/`MAX_PAGE_SIZE` ×4, `no_content()` ×2 → `api/pagination.py` |
| C8 | Frontend: phân trang infinite ×9, toast lỗi ×24, `Intl` formatter ×14 (đã có `DateCell`/`NumberCell`), `GlossaryTab` ≈ `ColloquialTab` (+ biến đếm module), loader privacy/terms, spinner toàn trang ×3, số 404 viết tay ×3, `isRateLimited` không dùng lại → `cursorPaging`, `useErrorToast`, `useFormatters`, `useEditableRows`, `FullPageSpinner`, `HttpStatus.NOT_FOUND` |

### D. Code chết, rule

| # | Chỗ |
|---|---|
| D1 | Bảng `corpus.sections` ghi mà không đọc; index `ix_chunk_versions_embedding_text_sha256` và payload index `document_id` Qdrant không query nào dùng → gỡ |
| D2 | Field `| None` của container luôn được gán, guard không bao giờ chạy (`dependencies.py:49-122`) → bắt buộc, gỡ guard |
| D3 | `collections.delete` purge hai lần; `gc` gọi `list_releases` ×3 → một lần |
| D4 | `Maintenance` (use case) nằm ở composition, mở kết nối psycopg ngoài pool → `application/` sau port, dùng sessionmaker |
| D5 | `owner_limits` là hàm module làm I/O; giới hạn nghiệp vụ ở `application` thay vì `domain`; số không tên `0.5`, `[:10]`, `[:6]`, `[:500]`; status chuỗi thay `RunStatus` (`context.py:5`) → hằng/policy trong domain |
| D6 | Frontend: cookie `sidebar_state` ghi mà không đọc (đọc nó làm `defaultOpen` hoặc gỡ cùng `js-cookie`); `HttpStatus` member không dùng; khóa i18n `invitations.invitedBy` không dùng (dùng một khóa có nội suy); `section-cards.tsx` chỉ admin dùng → vào feature admin |
| — *(moot)* | N+1 search của ReAct, `agent_model` dựng ở production, `route_after_guard` ×2, `record_search`/`record_tool_searches` trùng: gỡ cùng mục 4 |
