# pharma-lab

Công cụ offline tạo dữ liệu gốc cho backend `pharma-agent` từ nguồn nội bộ: **Dược thư Quốc gia Việt Nam** (PDF) và tờ hướng dẫn sử dụng thuốc (HTML đã crawl). Đầu ra là một knowledge bundle `knowledge-bundle/v1`; backend nạp bundle bằng `python scripts/corpus.py import`. pharma-lab không ghi thẳng vào Postgres hay Qdrant.

## Bắt đầu

```bash
# từ thư mục gốc của repo
uv sync    # uv workspace: backend `pharma-agent` và mọi thư viện dev của pharma-lab
cd lab/pharma-lab
```

| Trường hợp | Workflow |
| --- | --- |
| Build ở local, Kaggle GPU embed bundle và chấm rerank | [Local + Kaggle GPU](docs/guides/workflow-local-kaggle.md) |
| Không dùng Kaggle; mọi model chạy local | [Local CPU-only](docs/guides/workflow-local-only.md) |
| Đánh giá retrieval (dựng lại số liệu luận văn) | [Evaluation](docs/guides/evaluation.md) |
| Đánh giá end-to-end agent trên bộ golden | [E2E evaluation](docs/guides/e2e-evaluation.md) |

Kiểm máy đã đủ dữ liệu, model và khoá chưa: `uv run python tools/check_readiness.py` (từ `lab/pharma-lab/`).

## Luồng dữ liệu

```text
pharma-lab source crawl      sitemap -> data/sources/leaflets/ (html, danh sách URL, manifest)
pharma-lab build             PDF + HTML tờ hướng dẫn -> data/corpus/rag-final/ (sections + blocks)
pharma-lab validate          kiểm tra contract rag-final-v3
pharma-lab bundle export     rag-final -> data/corpus/formulary/ (knowledge-bundle/v1)
pharma-lab bundle embed      chunk_section của backend -> embeddings/<model_slug>.jsonl (Kaggle hoặc local)
python scripts/corpus.py import ../../lab/pharma-lab/data/corpus/formulary --collection formulary --publish   (chạy trong services/backend/)
pharma-lab evaluation build  bundle -> bộ câu hỏi gold data/evaluation/gold/ (section key)
pharma-lab embed queries     bộ gold -> cache vector query (Kaggle hoặc local)
pharma-lab retrieve          RetrievalService của backend -> data/evaluation/runs/<run>/candidates/
pharma-lab rerank            chấm reranker trên candidates của run -> rerank/<model>/ (local hoặc Kaggle)
pharma-lab metrics           Hit@K, MRR -> reports/baseline/ hoặc reports/rerank/<model>/, thư mục top<K>-window<N>/
```

## Mental model cho retrieval evaluation

- `--run` là tên workspace/thí nghiệm dùng chung cho retrieve, rerank và metrics; tên này không chọn thuật toán.
- `pharma-lab retrieve` chạy retrieval engine của lab (`pharma_lab.retrieval.engine`): text chunk đọc từ bundle `--bundle`, vector từ Qdrant đã nạp bằng `load_index`, không cần Postgres. Settings là `LabSettings` (`LAB_*`) đọc từ `.env` gốc repo (`--env-file`). `--retriever` là `bm25`, `dense` hoặc `hybrid`; `--prefetch-k`, `--candidate-k`, `--rrf-k` được đưa vào cấu hình retrieval. Với `dense` và `hybrid`, vector query lấy từ cache của `pharma-lab embed queries` (`--query-embeddings`); thiếu query nào thì lệnh dừng và báo, không embed lại qua endpoint.
- Run identity ghi `release_id`, `chunker_version` và `embedding_model`; release khác thì dùng tên run mới.
- `--model` của `pharma-lab rerank` là reranker model; `pharma-lab metrics` không chạy model.
- Mỗi run nằm trong một thư mục `data/evaluation/runs/<run>/`; `run.json` ghi identity và `origin` (`backend` hoặc `imported`). Mở lại run với input khác thì lệnh dừng và nêu các trường khác nhau; `--force` thay thế.

## Prerequisites chung

- `uv`, Docker và Docker Compose.
- PDF Dược thư, HTML tờ hướng dẫn và các file nguồn nhỏ (mappings, glossary, curated tables, danh sách âm tiết) dưới `data/sources/`; lần crawl đầu cần `pharma-lab source crawl --sitemap-url`.
- GGUF dưới `../ai-models/gguf/`.
- `.env` ở root của repo cho mọi thứ: `pharma-lab retrieve`, `python scripts/corpus.py import`, Kaggle và OpenRouter.

## Đầu ra

- `data/corpus/rag-final/`: `sections.jsonl`, `blocks.jsonl`, `manifest.json`, `validation_report.json` (contract `rag-final-v3`).
- `data/corpus/formulary/`: knowledge bundle bàn giao cho backend.
- `data/cache/text_embeddings/<model>.jsonl`: cache embedding theo `sha256(embedding_text)`, dùng lại giữa các lần build.
- `data/cache/query_embeddings/<model>.jsonl`, `data/cache/rerank_scores/<model>.jsonl`, `data/cache/kaggle_profiles/<workload>/<model>.json`, `data/cache/local_profiles/<workload>/<model>.json`: cache của `pharma-lab embed queries`, `pharma-lab rerank`, profile runtime Kaggle và profile reranker CPU local.
- `data/evaluation/runs/<run>/`: `run.json`, `candidates/`, `rerank/<model>/`, `reports/`.

Git chỉ giữ file nhỏ; phần còn lại nằm trong archive Kaggle, xem [data/README.md](data/README.md).

Chính sách bàn giao và artifact: [Downstream](docs/guides/downstream.md).

## Cấu trúc project

`src/pharma_lab/` xếp thành 11 tầng. Tầng trên được import tầng dưới; package cùng tầng không
import nhau. Package mới ngay dưới `pharma_lab/` phải được xếp vào một tầng thì lint-imports mới pass.

| Tầng | Package | Vai trò |
| --- | --- | --- |
| 1 | `cli/` | Entrypoint `uv run pharma-lab`, chỉ gọi xuống |
| 2 | `e2e/`, `data_archive/` | Harness chạy agent end-to-end; lưu trữ dữ liệu lên Kaggle |
| 3 | `evaluation/`, `orchestration/` | Dataset, retrieval qua backend, rerank, metrics; build và atomic publish `rag-final` |
| 4 | `bundle/` | Export, embed và evaluation chunks dựa trên `pharma_agent.domain.corpus` |
| 5 | `embeddings/` | Service embed local (llama.cpp) hoặc trên Kaggle |
| 6 | `integrations/kaggle/` | Reconciliation, checkpoint, session và worker chạy trên Kaggle |
| 7 | `corpus/` | Trích xuất PDF, crawl tờ hướng dẫn, canonical blocks, validation |
| 8 | `artifacts/` | Contract rag-final, manifest artifact đánh giá, publisher |
| 9 | `cache/` | Cache JSONL và embedding theo hash, đường dẫn cache theo model, khóa file |
| 10 | `runtime/` | Catalog model, llama.cpp client, compose, helper asyncio |
| 11 | `config/`, `hashing.py` | Đường dẫn, env; hàm hash thuần |

Quy tắc phụ thuộc được ép bằng import-linter (`[tool.importlinter]` trong `pyproject.toml`,
chạy `uv run lint-imports`):

- Thứ tự tầng ở bảng trên.
- `integrations/kaggle/workers/` không import backend (`pharma_agent`) và không import
  `config.paths`; mã worker được tải lên kernel Kaggle, nơi không có workspace pharma-lab.
- `pharma_lab` chỉ dùng mặt công khai của backend: không `pharma_agent.api`, không
  `pharma_agent.infra.persistence`. Danh sách module backend được dùng nằm trong
  `tests/test_backend_public_api.py`.

## CLI

Entrypoint duy nhất là `uv run pharma-lab`. Xem [CLI reference](docs/guides/cli-reference.md); `uv run pharma-lab COMMAND --help` cho default thực tế.

## Kiểm tra

```bash
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyrefly check --min-severity warn
uv run lint-imports
uv run pytest -q
```
