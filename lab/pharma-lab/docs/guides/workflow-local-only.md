# Local-only workflow

Mọi model chạy local qua llama.cpp trong `../../devops/compose/compose.local-models.yaml` (override của `../../devops/compose/compose.yaml`); không dùng Kaggle.

## 1. Kiểm tra môi trường

```bash
uv sync --directory ..    # ở repo root: một .venv chung cho uv workspace
uv run pharma-lab doctor --backend local
docker compose --project-directory ../.. -f ../../devops/compose/compose.yaml -f ../../devops/compose/compose.local-models.yaml up -d qdrant llama-embedding llama-reranker
```

## 2. Build, validate, export và embed

```bash
uv run pharma-lab build
uv run pharma-lab validate
uv run pharma-lab bundle export --output data/corpus/formulary --force
uv run pharma-lab bundle embed --bundle data/corpus/formulary --backend local --model qwen3-embedding:4b-q8_0
```

Embed local chạy trên CPU nên chậm; lệnh ghi cache sau mỗi lô, chạy lại để tiếp tục. Có thể bỏ bước embed khi import vào backend: `python scripts/corpus.py import` tự embed phần thiếu qua endpoint của backend.

## 3. Nạp bundle vào Qdrant của lab

Nạp bundle vào Qdrant của lab bằng `uv run pharma-lab bundle load --bundle data/corpus/formulary [--env-file FILE]`: lệnh ghi chunk và vector của model embedding trong `LAB_RETRIEVAL__EMBEDDING__*` vào alias `LAB_RETRIEVAL__QDRANT_COLLECTION`, in số điểm đã ghi, và báo lỗi nếu bundle chưa có vector của model đó (chạy `bundle embed` trước).  `pharma-lab retrieve` dừng và nhắc bước này nếu collection chưa có release của bundle. Import vào backend (`python scripts/corpus.py import`, chạy trong `services/backend/`) là việc riêng của backend, không cần cho evaluation.

## 4. Evaluation

```bash
uv run pharma-lab evaluation build --bundle data/corpus/formulary
uv run pharma-lab embed queries --backend local --model qwen3-embedding:4b-q8_0
uv run pharma-lab retrieve --run lab-bm25-k30 --retriever bm25 --candidate-k 30
uv run pharma-lab metrics --run lab-bm25-k30 --top-k 30
uv run pharma-lab retrieve --run lab-dense-qwen4b-v3-k20 --retriever dense --candidate-k 20
uv run pharma-lab metrics --run lab-dense-qwen4b-v3-k20 --top-k 20
uv run pharma-lab retrieve --run lab-hybrid-qwen4b-v3-p50-k20-rrf2 --retriever hybrid \
  --prefetch-k 50 --candidate-k 30 --rrf-k 2
uv run pharma-lab rerank --run lab-hybrid-qwen4b-v3-p50-k20-rrf2 --backend local --benchmark --model qwen3-reranker:4b-q8_0
uv run pharma-lab rerank --run lab-hybrid-qwen4b-v3-p50-k20-rrf2 --backend local --model qwen3-reranker:4b-q8_0
uv run pharma-lab metrics --run lab-hybrid-qwen4b-v3-p50-k20-rrf2 --top-k 20
```

`--benchmark` chọn cấu hình `llama-reranker` có p95 thấp nhất trên máy này và lưu profile ở `data/cache/local_profiles/rerank/`; lệnh rerank sau đó dựng service theo profile và gửi một request `/v1/rerank` cho mỗi câu hỏi. Benchmark và rerank cả run chạy lâu, nên chạy trong tmux.

Mỗi baseline cần ít nhất 30 candidates/query để tính Hit@30. Thêm `--limit 50` với tên run riêng để smoke test; bỏ `--limit` làm đổi run identity.

Rerank trên CPU có thể chạy nhiều giờ: chạy lệnh trong một cửa sổ tmux riêng (`tmux new-session -s rerank`). Mỗi lệnh `pharma-lab rerank` ghi dòng bắt đầu, kết quả và lỗi vào `data/work/logs/rerank/<model>.log`; file này còn sau khi máy khởi động lại.

## Troubleshooting

- `Expected hits from exactly one published release`: chạy `pharma-lab bundle load` trước.
- `Query embedding cache ... is missing`: chạy `pharma-lab embed queries --backend local` với đúng file evaluation và model embedding của lab (`LAB_RETRIEVAL__EMBEDDING__MODEL`).
- Run identity xung đột: chọn `--run` mới thay vì ghi đè artifact cũ.

Chi tiết lệnh: [CLI reference](cli-reference.md). Chính sách bàn giao: [Downstream](downstream.md).
