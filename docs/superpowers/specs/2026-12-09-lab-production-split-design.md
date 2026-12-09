# Tách lab khỏi production (design, đã thực hiện)

Ngày 2026-12-09, nhánh `v2.0.0`. Spec này đã được làm xong ở mức code; phần còn lại nằm ở
`plans/2026-12-09-lab-production-split.md` (việc của chủ dự án và phase 2). Bản dài ban đầu (phụ lục
review A–D, bảng ánh xạ file) nằm trong git history: `git log --follow -- docs/superpowers/specs/2026-12-09-lab-production-split-design.md`.

## 1. Ý định

Backend và frontend chỉ còn code production: một giải pháp đã chọn, viết theo `docs/engineering-guide.md`,
gọi model qua endpoint OpenAI-compatible (rerank qua `POST /v1/rerank`). Lab (`lab/pharma-lab`) là nơi khám
phá, không import `pharma_agent`. Hai bên chỉ gặp nhau ở **dữ liệu**: `knowledge-bundle/v2`. Khi lab tìm ra
giải pháp tốt hơn, backend viết lại theo chuẩn repo, không dùng chung code.

Thay quyết định cũ "lab đánh giá đúng agent production" (spec repo-standardization, đã xoá): lab giữ bản
agent riêng. Phép so sánh workflow/ReAct vẫn công bằng vì cả hai nằm trong lab, cùng công cụ và cùng
interface gọi model.

## 2. Kết quả (đã có trong code)

- **Backend** chỉ còn pipeline production: guard → rephrase → hybrid search → rerank → judge/refine →
  answer. Đã gỡ ReAct, SystemOne/Jev, `langchain-openai`, `typesafe-sdk`, `PipelineOptions` và mọi công tắc
  ablation, mode retrieval `dense`/`bm25`, tham số chunking nghiên cứu, lối vào cho lab.
- **Lab** không import `pharma_agent` (import-linter `pharma_lab never imports the backend`, kiểm cả
  `tests/`). Bố cục theo luồng, import một chiều:
  `common ← kaggle, models ← corpus ← bundle ← retrieval ← agents ← e2e ← cli`; `experiments/` nằm ngoài
  package (không ai import nó). Lab không dùng Postgres: chunk đọc từ bundle, Qdrant chỉ giữ vector và payload
  lọc; kernel Kaggle e2e chạy mã của lab.
- **Run identity v2:** `run.json` mới, `release_id` lấy từ digest bundle; mọi run cũ đã migrate (không
  chạy lại model). `e2e report` và `tools/phase_d_tables.py` ra bảng như trước.
- **Bản review `services/` 2026-12-09:** mọi mục A (lỗi, bảo mật), B (hiệu năng), C (trùng lặp), D (code chết)
  đã sửa, mỗi mục có test (backend: test tái hiện trước; frontend: test cạnh code).

## 3. Bundle `knowledge-bundle/v2`

- `chunks.jsonl`: mỗi dòng một chunk với đúng trường backend lưu (`chunk_version_id`, `document_id`,
  `ordinal`, `section_keys`, `headings`, trang, `context_header`, `chunk_text`, `colloquial`,
  `term_annotations`, `embedding_text_sha256`, `embedding_text`). Giữ `documents.jsonl`, glossary, colloquial.
  Manifest có `chunker_version` (`chunker-v2`).
- `embeddings/<model_slug>.jsonl` theo `embedding_text_sha256`, tuỳ chọn. Vector GGUF trong bundle chỉ phục vụ
  lab và stack local; production embed bằng model của endpoint production
  (`qwen/qwen3-embedding-8b`, 4096 chiều, qua OpenRouter).
- Backend chỉ đọc v2, import chunk nguyên trạng (không chia lại), từ chối chunk có `sha256(embedding_text)`
  hoặc chunk id sai (`identity.py`). Thứ tự lấy vector: (1) vector trong bundle đúng model và số chiều;
  (2) vector Qdrant đã có cho cùng `chunk_version_id`; (3) còn thiếu mới embed qua endpoint. Chunker không
  chạy lúc import nên chunker lệch không bao giờ sinh bước 3.
- `scripts/corpus.py import` in số chunk cần embed và ước tính token/chi phí, rồi hỏi
  `Embed N chunks (~T tokens) with <model>? [y/N]` (`--yes` bỏ qua). Publish từ app không hỏi (đã có quota).
- Tài liệu người dùng soạn trong app: backend tự chia chunk rồi đi qua cùng đường import.
- `lab/pharma-lab/data/corpus/formulary` hiện là bundle v2 (13.412 chunk, 3.120 tài liệu) kèm vector 5 model
  GGUF; bundle nghiên cứu (`formulary-plain`, `formulary-sections`) chỉ chạy trong lab.

## 4. Đường gọi model và credential (quyết định của chủ dự án, 2026-12-09)

- **Production:** mọi model (LLM, embedding, rerank) qua OpenRouter.
- **Thực nghiệm chính:** GPT Luna (`gpt-6-luna`, đổi bằng `LAB_CODEX_MODEL`) qua `cli-proxy-api` chạy trong
  kernel Kaggle, chỉ credential `codex` (tối đa 4 file, proxy xoay vòng), cùng reranker GPU và embedding của
  kernel: `--llm codex --with-proxy-credentials`. Preset lab chỉ còn `qwen` và `codex`. Chủ dự án chấp nhận
  rủi ro điều khoản OpenAI; giữ dataset private xoá sau lượt chạy, proxy chỉ nghe `127.0.0.1`, giới hạn
  request đồng thời (`max_in_flight=2`). reasoning tắt cho mọi model của thí nghiệm (Qwen `enable_thinking=false`, GPT `reasoning_effort="none"`); proxy chấp nhận `none` hay không chưa kiểm.
- **Chỉ `codex` (chủ dự án, 2026-12-09):** thực nghiệm chỉ gọi model qua credential `codex` (GPT Luna, GPT Sol làm trần); Anthropic và Google siết dùng token thuê bao ở công cụ bên thứ ba. Judge chính dùng model GPT qua backend `openai-compatible`; backend `claude-code` vẫn có trong mã nhưng không dùng cho bài.
- **Judge v2:** giao diện `JudgeBackend` (`openai-compatible` | `claude-code`); mỗi lượt ghi token, chi phí,
  giây (`judge-usage.jsonl`). `claude-code` chạy `claude -p` trong thư mục trống, tắt công cụ, bỏ cài đặt
  user và MCP, token lấy từ `CLAUDE_CODE_OAUTH_TOKEN` / `.env` / token mặc định của alias `claude-token`
  (`~/.config/claude/`). Chạy thử 50 câu trước khi dùng cho cả ma trận (`docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục J)`).
  Rủi ro đã nêu: golden v4 do Claude duyệt nên bài phải ghi thiên vị tự ưu ái vào phần hạn chế.
- **Quota Kaggle:** 3 tài khoản `acc1`–`acc3`, 30 giờ mỗi tài khoản (đặt lại 2026-12-12).

## 5. Ràng buộc còn hiệu lực

Python 3.12, một uv workspace một lock; luật repo ở `AGENTS.md` và `docs/engineering-guide.md`. Agent được
`git commit` (không attribution), không `git push`, không `--no-verify`. `lab/pharma-lab/data` (gitignored,
lớn) không tạo lại. Prompt LLM theo `docs/prompting-instruction.md`. Số liệu paper lấy từ `docs/report/`.
Không import `pharma_agent` trong lab; không nới rule, không `ignore_imports`/`noqa`/`type: ignore`.
